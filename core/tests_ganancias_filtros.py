"""Regresión: filtros de periodo del módulo de Ganancias.

- Antes solo leía GananciaDiaria (que solo existía tras «Actualizar» los
  últimos 30 días) → cualquier otro periodo salía en blanco/$0.
- Ahora calcula al vuelo los días sin registro guardado, ofrece selector
  de periodo (hoy/mes/año/rango) y respeta el rango al «Guardar periodo».
- También verifica el filtro mes/año de Gastos en hora local (no UTC).
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (Categoria, DetalleVenta, Gasto, GananciaDiaria,
                     PerfilUsuario, Producto, Venta)


class GananciasFiltrosTest(TestCase):
    def setUp(self):
        u = User.objects.create_user('gan_filtros', password='x12345')
        PerfilUsuario.objects.filter(user=u).update(rol='admin')
        self.client.login(username='gan_filtros', password='x12345')
        self.cat = Categoria.objects.create(nombre='GanFiltros')
        self.prod = Producto.objects.create(
            nombre='ProdGanF', unidad_medida='unidades',
            precio_compra=D('2'), precio_venta=D('10'), stock=D('50'),
            categoria=self.cat)
        self.hoy = timezone.localdate()
        self.antiguo = date.fromordinal(self.hoy.toordinal() - 45)
        # En enero, `antiguo` cae en el AÑO ANTERIOR: el filtro «año»
        # lo excluye con razón. Para el test de «año: ambas» usamos
        # un día distinto de hoy pero dentro del año en curso.
        self.en_ano = date.fromordinal(self.hoy.toordinal() - 1)
        if self.en_ano.year != self.hoy.year:
            self.en_ano = date(self.hoy.year, 1, 1)
        self.reciente = date.fromordinal(self.hoy.toordinal() - 10)

    def _vender(self, dia, total=D('100')):
        v = Venta.objects.create(
            numero_venta=Venta.generar_numero(), total=total,
            metodo_pago='efectivo', monto_recibido=total)
        when = timezone.make_aware(datetime.combine(dia, time(15, 0)))
        Venta.objects.filter(pk=v.pk).update(fecha_venta=when)
        DetalleVenta.objects.create(
            venta=v, producto=self.prod, cantidad=D('10'),
            precio_unitario=D('10'), costo_unitario_base=D('2'))
        return v

    def _gastar(self, cuando, monto=D('20')):
        g = Gasto.objects.create(
            cantidad_efectivo=monto, cantidad_transferencia=D('0'),
            descripcion='Prueba filtro')
        Gasto.objects.filter(pk=g.pk).update(fecha_gasto=cuando)
        return g

    def test_filtro_por_rango_antiguo_muestra_info_sin_registro_guardado(self):
        """Caso del bug: periodo fuera de los últimos 30 días → $0."""
        self._vender(self.antiguo, D('333'))
        self.assertEqual(GananciaDiaria.objects.count(), 0)
        r = self.client.get(reverse('core:ganancias_lista'), {
            'periodo': 'rango',
            'desde': str(date.fromordinal(self.antiguo.toordinal() - 2)),
            'hasta': str(date.fromordinal(self.antiguo.toordinal() + 2)),
        })
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('333.00', html)  # venta del periodo antiguo aparece
        self.assertIn(self.antiguo.strftime('%d/%m/%Y'), html)

    def test_filtros_hoy_mes_ano(self):
        self._vender(self.hoy, D('111'))
        self._vender(self.en_ano, D('222'))
        # Hoy: solo la de hoy.
        r = self.client.get(reverse('core:ganancias_lista'), {'periodo': 'hoy'})
        self.assertContains(r, '111.00')
        self.assertNotContains(r, '222.00')
        # Mes: incluye hoy (y no la de 45 días atrás salvo mismo mes, raro).
        r = self.client.get(reverse('core:ganancias_lista'), {'periodo': 'mes'})
        self.assertContains(r, '111.00')
        # Año: ambas (ambas ventas dentro del año actual).
        r = self.client.get(reverse('core:ganancias_lista'), {'periodo': 'ano'})
        self.assertContains(r, '111.00')
        self.assertContains(r, '222.00')
        self.assertContains(r, 'name="periodo"')

    def test_rango_invertido_no_falla_y_muestra_datos(self):
        self._vender(self.reciente, D('150'))
        d1 = str(date.fromordinal(self.reciente.toordinal() - 2))
        d2 = str(date.fromordinal(self.reciente.toordinal() + 2))
        r = self.client.get(reverse('core:ganancias_lista'),
                            {'periodo': 'rango', 'desde': d2, 'hasta': d1})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '150.00')

    def test_guardar_periodo_crea_registros_solo_de_ese_rango(self):
        self._vender(self.antiguo, D('444'))
        r = self.client.post(reverse('core:ganancias_actualizar'), {
            'todo': '1',
            'desde': str(self.antiguo),
            'hasta': str(self.antiguo),
        })
        self.assertEqual(r.status_code, 302)
        self.assertTrue(GananciaDiaria.objects.filter(fecha=self.antiguo).exists())
        # Regresión: GET sobre días YA GUARDADOS no debe fallar con
        # KeyError (p. ej. 'ganancia_fiada') ni mezclar mal los totales.
        r = self.client.get(reverse('core:ganancias_lista'), {
            'periodo': 'rango',
            'desde': str(self.antiguo),
            'hasta': str(self.antiguo),
        })
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '444.00')

    def test_rango_mixto_guardado_y_no_guardado(self):
        """Un día con GananciaDiaria + otro sin ella en el mismo filtro."""
        self._vender(self.reciente, D('120'))
        self._vender(date.fromordinal(self.reciente.toordinal() + 1), D('80'))
        # Guardar solo el primer día.
        self.client.post(reverse('core:ganancias_actualizar'), {
            'todo': '1', 'desde': str(self.reciente), 'hasta': str(self.reciente)})
        r = self.client.get(reverse('core:ganancias_lista'), {
            'periodo': 'rango',
            'desde': str(self.reciente),
            'hasta': str(date.fromordinal(self.reciente.toordinal() + 1)),
        })
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('120.00', html)
        self.assertIn('80.00', html)

    def test_gastos_filtro_mes_respeta_hora_local_de_la_noche(self):
        # 23:30 del último día del mes anterior en hora local = madrugada
        # del mes siguiente en UTC: __year/__month lo perdía.
        mes_pasado = self.hoy.replace(day=1) - timedelta(days=1)
        cuando = timezone.make_aware(datetime.combine(
            mes_pasado, time(23, 30)))
        self._gastar(cuando, D('77'))
        r = self.client.get(reverse('core:gasto_lista'), {
            'periodo': 'mes', 'fecha': mes_pasado.strftime('%Y-%m-%d')})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '77.00')
