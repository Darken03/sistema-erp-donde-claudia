"""Recepción obligatoria al abrir turno y fondo de caja del proveedor."""
from datetime import timedelta
from decimal import Decimal as D
import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .fondo import estado_fondo_proveedor
from .ganancias import calcular_dia
from .models import (
    AbonoDeuda, Categoria, ConfiguracionTienda, ConteoRecepcion, Deuda,
    Deudor, DetalleVenta, Empleado, PerfilUsuario, Producto,
    RetiroFondoProveedor, Turno, Venta,
)


def _usuario(username, rol='cajero'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    u.refresh_from_db()
    return u


class RecepcionTurnoTest(TestCase):
    def setUp(self):
        self.admin = _usuario('rec_admin', 'admin')
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.cajero = _usuario('rec_cajero', 'cajero')
        self.empleado = Empleado.objects.create(
            user=self.cajero, salario=0, activo=True)
        self.cat = Categoria.objects.create(nombre='Bebidas')
        self.prod = Producto.objects.create(
            nombre='Botella prueba', codigo='PRD-REC-1',
            categoria=self.cat, unidad_medida='unidades',
            precio_compra=D('10'), precio_venta=D('20'),
            stock=D('12'), visible_pos=True)

    def _abrir(self):
        self.client.login(username='rec_admin', password='x12345')
        r = self.client.post(reverse('core:turno_abrir', args=[self.empleado.pk]))
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        return ConteoRecepcion.objects.get(turno__empleado=self.empleado)

    def test_turno_abierto_exige_recepcion_antes_de_vender(self):
        rec = self._abrir()
        self.assertEqual(rec.estado, 'pendiente')

        self.client.login(username='rec_cajero', password='x12345')
        r = self.client.get(reverse('core:pos'))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, reverse('core:recepcion_contar'))

        r = self.client.post(reverse('core:pos_procesar'),
                             data=json.dumps({'items': []}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)

        r = self.client.get(reverse('core:recepcion_contar'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Botella prueba')
        # Conteo a ciegas: no se muestra el stock del sistema.
        self.assertNotContains(r, '12.000')

        r = self.client.post(reverse('core:recepcion_contar'),
                             {f'cant_{self.prod.pk}': '10'})
        self.assertEqual(r.status_code, 302)
        rec.refresh_from_db()
        self.assertEqual(rec.estado, 'completado')
        self.assertEqual(rec.lineas.count(), 1)
        linea = rec.lineas.first()
        self.assertEqual(linea.cantidad, D('10'))
        self.assertEqual(linea.stock_sistema, D('12'))
        self.assertEqual(linea.diferencia, D('-2'))

        # Ya puede entrar al POS.
        self.assertEqual(self.client.get(reverse('core:pos')).status_code, 200)

    def test_admin_consulta_y_marca_la_recepcion(self):
        rec = self._abrir()
        self.client.login(username='rec_cajero', password='x12345')
        self.client.post(reverse('core:recepcion_contar'),
                         {f'cant_{self.prod.pk}': '10'})
        self.client.logout()

        self.client.login(username='rec_admin', password='x12345')
        r = self.client.get(reverse('core:recepcion_lista'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'rec_cajero')
        r = self.client.get(reverse('core:recepcion_detalle', args=[rec.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Botella prueba')
        self.assertContains(r, '10.000')
        self.assertContains(r, '12.000')
        self.assertContains(r, '-2.000')

        r = self.client.post(reverse('core:recepcion_detalle', args=[rec.pk]),
                             {'conforme': '0'})
        self.assertEqual(r.status_code, 302)
        rec.refresh_from_db()
        self.assertFalse(rec.conforme)
        self.assertEqual(rec.revisado_por, self.admin)


class FondoProveedorTest(TestCase):
    def setUp(self):
        self.admin = _usuario('fon_admin', 'admin')
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.cajero = _usuario('fon_cajero', 'cajero')
        self.cat_prov = Categoria.objects.create(nombre='Botellas Proveedor')
        self.cat_otra = Categoria.objects.create(nombre='Otros')
        self.prod_prov = Producto.objects.create(
            nombre='Botella', unidad_medida='unidades',
            precio_compra=D('10'), precio_venta=D('25'),
            categoria=self.cat_prov, stock=D('100'))
        self.prod_otro = Producto.objects.create(
            nombre='Pan', unidad_medida='unidades',
            precio_compra=D('5'), precio_venta=D('10'),
            categoria=self.cat_otra, stock=D('100'))
        cfg = ConfiguracionTienda.get_solo()
        cfg.categoria_fondo = self.cat_prov
        cfg.save(update_fields=['categoria_fondo'])
        self.client.login(username='fon_admin', password='x12345')
        self.hoy = timezone.localdate()

    def _vender(self, producto, total, numero):
        v = Venta.objects.create(
            numero_venta=numero, cajero=self.cajero,
            subtotal=total, total=total, metodo_pago='efectivo',
            monto_recibido=total, cambio=D('0'))
        inicio, _ = __import__('core.fechas', fromlist=['rango_fecha_local']).rango_fecha_local(self.hoy)
        Venta.objects.filter(pk=v.pk).update(fecha_venta=inicio + timedelta(hours=12))
        DetalleVenta.objects.create(
            venta=v, producto=producto, cantidad=D('1'), cantidad_base=D('1'),
            precio_unitario=total, subtotal=total, costo_unitario_base=D('10'))
        return v

    def test_fondo_acumula_100_porciento_y_permite_retirar(self):
        self._vender(self.prod_prov, D('1000'), 'VTA-FON-1')
        self._vender(self.prod_otro, D('500'), 'VTA-FON-2')
        estado = estado_fondo_proveedor()
        self.assertEqual(estado['categoria'], self.cat_prov)
        self.assertEqual(estado['total_ingresos'], D('1000'))
        self.assertEqual(estado['saldo'], D('1000'))

        r = self.client.get(reverse('core:fondo_proveedor'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '1000.00')

        # Retiro válido.
        r = self.client.post(reverse('core:fondo_proveedor'),
                             {'monto': '400', 'nota': 'Pago proveedor'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(RetiroFondoProveedor.objects.count(), 1)
        self.assertEqual(estado_fondo_proveedor()['saldo'], D('600'))

        # Retiro mayor al saldo se rechaza.
        self.client.post(reverse('core:fondo_proveedor'), {'monto': '999'})
        self.assertEqual(RetiroFondoProveedor.objects.count(), 1)
        self.assertEqual(estado_fondo_proveedor()['saldo'], D('600'))

        # Las ventas siguen contando normalmente en ganancias.
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['total_ventas'], D('1500'))

    def test_venta_cancelada_no_cuenta_al_fondo(self):
        v = self._vender(self.prod_prov, D('800'), 'VTA-FON-3')
        v.cancelada = True
        v.save()
        self.assertEqual(estado_fondo_proveedor()['saldo'], D('0'))

    def test_pendientes_solo_muestran_lo_no_liquidado_y_historico_todo(self):
        self._vender(self.prod_prov, D('300'), 'VTA-FON-4A')
        self._vender(self.prod_prov, D('700'), 'VTA-FON-4B')
        RetiroFondoProveedor.objects.create(
            categoria=self.cat_prov, monto=D('400'),
            nota='Abono', registrado_por=self.admin)

        estado = estado_fondo_proveedor()
        self.assertEqual(len(estado['pendientes']), 1)
        self.assertEqual(estado['pendientes'][0]['saldo_pendiente'], D('600'))
        self.assertEqual(len(estado['ingresos']), 2)

        r = self.client.get(reverse('core:fondo_proveedor'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Pendientes de liquidar')
        self.assertContains(r, '600.00')
        self.assertContains(r, 'Ver histórico')
        self.assertNotContains(r, 'VTA-FON-4A')

        r = self.client.get(reverse('core:fondo_proveedor'), {'ver': 'historico'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Histórico de entradas al fondo')
        self.assertContains(r, 'VTA-FON-4A')
        self.assertContains(r, 'VTA-FON-4B')

    def test_deuda_de_la_categoria_entra_al_fondo_solo_al_abonar(self):
        deudor = Deudor.objects.create(nombre='Cliente', apellido='Prueba')
        deuda = Deuda.objects.create(
            numero_deuda=Deuda.generar_numero(), deudor=deudor,
            tipo='producto', producto=self.prod_prov,
            cantidad=D('20'), cantidad_base=D('20'),
            precio_unitario=D('25'), monto=D('500'),
            registrada_por=self.cajero)
        # Aún no se cobra: no debe aparecer en el fondo.
        estado = estado_fondo_proveedor()
        self.assertEqual(estado['saldo'], D('0'))
        self.assertEqual(estado['pendientes'], [])

        AbonoDeuda.objects.create(
            deuda=deuda, monto=D('200'), metodo='efectivo',
            registrada_por=self.cajero)
        estado = estado_fondo_proveedor()
        self.assertEqual(estado['total_abonos'], D('200'))
        self.assertEqual(estado['saldo'], D('200'))
        self.assertEqual(len(estado['pendientes']), 1)
        self.assertEqual(estado['pendientes'][0]['saldo_pendiente'], D('200'))
        self.assertEqual(estado['pendientes'][0]['tipo'], 'abono')

        AbonoDeuda.objects.create(
            deuda=deuda, monto=D('300'), metodo='transferencia',
            registrada_por=self.cajero)
        self.assertEqual(estado_fondo_proveedor()['saldo'], D('500'))

    def test_abono_de_otra_categoria_no_entra_al_fondo(self):
        deudor = Deudor.objects.create(nombre='Otro', apellido='Cliente')
        deuda = Deuda.objects.create(
            numero_deuda=Deuda.generar_numero(), deudor=deudor,
            tipo='producto', producto=self.prod_otro,
            cantidad=D('5'), cantidad_base=D('5'),
            precio_unitario=D('10'), monto=D('50'),
            registrada_por=self.cajero)
        AbonoDeuda.objects.create(
            deuda=deuda, monto=D('50'), metodo='efectivo',
            registrada_por=self.cajero)
        self.assertEqual(estado_fondo_proveedor()['saldo'], D('0'))
