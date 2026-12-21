"""Registro diario de ganancias y bono del 1% por cajera."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .fechas import rango_fecha_local
from .ganancias import calcular_dia, detalle_productos_dia
from .models import (
    AbonoDeuda, BonoCajeraDiario, Deuda, Deudor, DetalleVenta, Empleado,
    GananciaDiaria, Gasto, PerfilUsuario, Producto, Venta,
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


class GananciasDeudasTest(TestCase):
    """Devengado: la deuda de producto es venta el día que se entrega."""

    def setUp(self):
        self.user = User.objects.create_user(username='cajeroDeuda', password='x')
        PerfilUsuario.objects.filter(user=self.user).update(rol='cajero')
        self.user.refresh_from_db()
        self.empleado = Empleado.objects.create(
            user=self.user, salario=0, activo=True)
        self.deudor = Deudor.objects.create(nombre='Cliente', apellido='Deuda')
        self.producto = Producto.objects.create(
            nombre='Producto Fiado', unidad_medida='unidades',
            precio_compra=D('100'), precio_venta=D('200'), stock=D('20'))
        self.hoy = timezone.localdate()

    def _deuda_producto(self, monto, cantidad_base=1, costo=100):
        return Deuda.objects.create(
            numero_deuda=Deuda.generar_numero(), deudor=self.deudor,
            tipo='producto', producto=self.producto,
            cantidad=D(str(cantidad_base)), cantidad_base=D(str(cantidad_base)),
            precio_unitario=D('200'), costo_unitario_base=D(str(costo)),
            monto=D(str(monto)), registrada_por=self.user)

    def test_deuda_de_producto_es_venta_y_utilidad_al_registrarse(self):
        self._deuda_producto(200)
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['total_ventas'], D('200'))
        self.assertEqual(datos['ventas_fiadas'], D('200'))
        self.assertEqual(datos['costo_fiado'], D('100'))
        self.assertEqual(datos['ganancia_fiada'], D('100'))
        self.assertEqual(datos['ganancia_neta'], D('100'))
        self.assertEqual(datos['deuda_pendiente'], D('200'))

    def test_abono_no_vuelve_a_contar_utilidad(self):
        deuda = self._deuda_producto(200)
        AbonoDeuda.objects.create(
            deuda=deuda, monto=D('200'), metodo='efectivo',
            registrada_por=self.user)
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['total_ventas'], D('200'))
        self.assertEqual(datos['ganancia_neta'], D('100'))
        self.assertEqual(datos['cobranzas_deudas'], D('200'))
        self.assertEqual(datos['deuda_pendiente'], D('0'))

    def test_deuda_de_dinero_no_genera_utilidad(self):
        Deuda.objects.create(
            numero_deuda=Deuda.generar_numero(), deudor=self.deudor,
            tipo='dinero', monto=D('500'), registrada_por=self.user)
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['total_ventas'], D('0'))
        self.assertEqual(datos['ganancia_neta'], D('0'))
        self.assertEqual(datos['deuda_pendiente'], D('500'))

    def test_bono_incluye_ventas_fiadas_de_la_cajera(self):
        v = Venta.objects.create(
            numero_venta='VTA-DEU-1', cajero=self.user,
            subtotal=D('190000'), total=D('190000'), metodo_pago='efectivo',
            monto_recibido=D('190000'), cambio=D('0'))
        inicio, _ = rango_fecha_local(self.hoy)
        Venta.objects.filter(pk=v.pk).update(fecha_venta=inicio + timedelta(hours=12))
        self._deuda_producto(30000)
        datos = calcular_dia(self.hoy)
        self.assertEqual(datos['total_ventas'], D('220000'))
        self.assertEqual(datos['bono_total'], D('2200'))
        self.assertEqual(
            BonoCajeraDiario.objects.get(fecha=self.hoy).total_ventas,
            D('220000'))

    def test_detalle_por_producto_incluye_contado_fiado_stock_y_ganancia(self):
        venta = Venta.objects.create(
            numero_venta='VTA-DET-1', cajero=self.user,
            subtotal=D('400'), total=D('400'), metodo_pago='efectivo',
            monto_recibido=D('400'), cambio=D('0'))
        inicio, _ = rango_fecha_local(self.hoy)
        Venta.objects.filter(pk=venta.pk).update(
            fecha_venta=inicio + timedelta(hours=11))
        DetalleVenta.objects.create(
            venta=venta, producto=self.producto, cantidad=D('2'),
            cantidad_base=D('2'), precio_unitario=D('200'),
            subtotal=D('400'), costo_unitario_base=D('100'))
        self._deuda_producto(600, cantidad_base=3)

        filas = detalle_productos_dia(self.hoy)
        self.assertEqual(len(filas), 1)
        fila = filas[0]
        self.assertEqual(fila['producto'], self.producto)
        self.assertEqual(fila['cantidad'], D('5'))
        self.assertEqual(fila['cantidad_contado'], D('2'))
        self.assertEqual(fila['cantidad_fiado'], D('3'))
        self.assertEqual(fila['ingreso'], D('1000'))
        self.assertEqual(fila['costo'], D('500'))
        self.assertEqual(fila['ganancia'], D('500'))
        self.assertEqual(fila['precio_venta'], D('200'))
        self.assertEqual(fila['precio_costo'], D('100'))
        self.assertEqual(fila['stock_actual'], D('20'))

        admin = User.objects.create_user(username='adminDet', password='x')
        PerfilUsuario.objects.filter(user=admin).update(rol='admin')
        admin.refresh_from_db()
        admin.is_staff = True
        admin.is_superuser = True
        admin.save()
        self.client.login(username='adminDet', password='x')
        r = self.client.get(reverse(
            'core:ganancia_detalle', args=[self.hoy.isoformat()]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Productos vendidos ese día')
        self.assertContains(r, 'Producto Fiado')
