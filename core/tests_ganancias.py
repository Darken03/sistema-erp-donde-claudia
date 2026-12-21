"""Registro diario de ganancias y bono del 1% por cajera."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .fechas import rango_fecha_local
from .ganancias import calcular_dia
from .models import (
    BonoCajeraDiario, DetalleVenta, Empleado, GananciaDiaria, Gasto,
    PerfilUsuario, Producto, Venta,
)


class GananciasDiariasTest(TestCase):
    def setUp(self):
        self.cajero = User.objects.create_user(username='cajeroGan', password='x')
        PerfilUsuario.objects.filter(user=self.cajero).update(rol='cajero')
        self.empleado = Empleado.objects.create(
            user=self.cajero, salario=0, activo=True)
        self.producto = Producto.objects.create(
            nombre='Producto Ganancia', unidad_medida='unidades',
            precio_compra=D('100'), precio_venta=D('200'), stock=D('5000'))
        self.hoy = timezone.localdate()

    def _venta(self, total, numero):
        v = Venta.objects.create(
            numero_venta=numero, cajero=self.cajero,
            subtotal=D(str(total)), total=D(str(total)),
            metodo_pago='transferencia', monto_recibido=D('0'),
            monto_transferencia=D(str(total)), cambio=D('0'))
        inicio, _ = rango_fecha_local(self.hoy)
        Venta.objects.filter(pk=v.pk).update(
            fecha_venta=inicio + timedelta(hours=12))
        DetalleVenta.objects.create(
            venta=v, producto=self.producto, cantidad=D('1'),
            cantidad_base=D('1'), precio_unitario=D(str(total)),
            subtotal=D(str(total)), costo_unitario_base=D('100'))
        return v

    def test_bono_un_por_ciento_sobre_el_total_al_superar_umbral(self):
        self._venta(250000, 'VTA-GAN-1')
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['total_ventas'], D('250000'))
        self.assertEqual(datos['bono_total'], D('2500'))

        registro = GananciaDiaria.objects.get(fecha=self.hoy)
        self.assertEqual(registro.bono_total, D('2500'))
        bono = BonoCajeraDiario.objects.get(fecha=self.hoy)
        self.assertEqual(bono.total_ventas, D('250000'))
        self.assertEqual(bono.bono, D('2500'))
        self.assertEqual(bono.empleado, self.empleado)

    def test_sin_bono_si_no_supera_el_umbral(self):
        self._venta(190000, 'VTA-GAN-2')
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['bono_total'], D('0'))
        self.assertEqual(BonoCajeraDiario.objects.filter(fecha=self.hoy).count(), 1)
        self.assertEqual(
            BonoCajeraDiario.objects.get(fecha=self.hoy).bono, D('0'))

    def test_ganancia_neta_resta_costo_y_gastos(self):
        self._venta(1000, 'VTA-GAN-3')
        Gasto.objects.create(
            numero_gasto=Gasto.generar_numero(), cajero=self.cajero,
            cantidad_efectivo=D('100'), cantidad_transferencia=D('0'),
            categoria='caja')
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['costo_ventas'], D('100'))
        self.assertEqual(datos['ganancia_bruta'], D('900'))
        self.assertEqual(datos['gastos'], D('100'))
        self.assertEqual(datos['ganancia_neta'], D('800'))
        self.assertEqual(datos['ticket_promedio'], D('1000'))

    def test_recalcular_el_mismo_dia_no_duplica_bonos(self):
        self._venta(250000, 'VTA-GAN-4')
        calcular_dia(self.hoy)
        calcular_dia(self.hoy)
        self.assertEqual(
            BonoCajeraDiario.objects.filter(fecha=self.hoy).count(), 1)
        self.assertEqual(GananciaDiaria.objects.filter(fecha=self.hoy).count(), 1)

    def test_vista_detalle_acepta_la_fecha_de_la_url(self):
        admin = User.objects.create_user(username='adminGan', password='x')
        PerfilUsuario.objects.filter(user=admin).update(rol='admin')
        admin.refresh_from_db()
        admin.is_staff = True
        admin.is_superuser = True
        admin.save()
        self._venta(250000, 'VTA-GAN-5')
        calcular_dia(self.hoy)

        self.client.login(username='adminGan', password='x')
        r = self.client.get(reverse(
            'core:ganancia_detalle', args=[self.hoy.isoformat()]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Bono por cajera')
        self.assertContains(r, '2500')
