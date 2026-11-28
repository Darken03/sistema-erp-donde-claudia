"""Regresiones del IPB y el dashboard con fechas locales (America/Havana).

En MySQL, DATE(campo) se evalúa en UTC: las operaciones de la noche cubana
(19:00-23:59 local) se guardan en el día siguiente UTC y desaparecían del
IPB, de las entradas y del resumen de ganancias.

También cubre el caso de un stock_inicial negativo arrastrado de días
anteriores, que hacía que el stock final del IPB no cuadrara con la
existencia real del producto.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    Deuda, Deudor, DetalleVenta, EntradaProducto, InventarioDiario,
    PerfilUsuario, Producto, Venta,
)
from .views import _obtener_datos_ipb, _rango_fecha_local, _sincronizar_inventario_dia


@override_settings(TIME_ZONE='America/Havana')
class IpbDiaLocalTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='ipb_dia_local', password='x')
        self.producto = Producto.objects.create(
            nombre='Producto IPB Dia Local',
            unidad_medida='unidades',
            precio_compra=Decimal('10'),
            precio_venta=Decimal('25'),
            stock=Decimal('100'),
        )

    def _crear_venta(self, cuando, numero):
        venta = Venta.objects.create(
            numero_venta=numero, cajero=self.user,
            subtotal=Decimal('25'), total=Decimal('25'),
            metodo_pago='efectivo', monto_recibido=Decimal('25'),
        )
        Venta.objects.filter(pk=venta.pk).update(fecha_venta=cuando)
        DetalleVenta.objects.create(
            venta=venta, producto=self.producto,
            cantidad=1, cantidad_base=1,
            precio_unitario=Decimal('25'), subtotal=Decimal('25'),
            costo_unitario_base=Decimal('10'),
        )

    def _crear_entrada(self, cuando):
        entrada = EntradaProducto.objects.create(
            numero_entrada='ENT-DIA-LOCAL-1', producto=self.producto,
            cantidad=Decimal('5'), costo_unitario=Decimal('10'),
        )
        EntradaProducto.objects.filter(pk=entrada.pk).update(fecha_entrada=cuando)

    def test_ipb_cuenta_ventas_entradas_y_ganancia_de_la_noche_local(self):
        dia = timezone.localdate()
        noche = timezone.make_aware(datetime.combine(dia, time(23, 30)))
        # En UTC ya es el día siguiente: con __date=fecha estas filas se pierden.
        self.assertGreater(
            noche.astimezone(timezone.UTC).date(), dia,
            'La zona local debe estar al oeste de UTC')

        self._crear_venta(noche, 'VTA-DIA-LOCAL-1')
        self._crear_entrada(noche)

        _sincronizar_inventario_dia(dia)
        datos = _obtener_datos_ipb(dia)

        self.assertEqual(datos['resumen']['total_ventas'], Decimal('1'))
        self.assertEqual(datos['resumen']['total_entradas'], Decimal('5'))
        self.assertEqual(datos['resumen']['total_ingreso'], 25.0)
        self.assertGreater(datos['resumen']['total_ganancia'], 0)
        fila = datos['reporte'][0]
        self.assertEqual(fila['ventas'], Decimal('1'))
        self.assertEqual(fila['entradas'], Decimal('5'))

    def test_rango_local_cubre_todo_el_dia(self):
        dia = timezone.localdate()
        inicio, fin = _rango_fecha_local(dia)
        self.assertEqual(inicio.date(), dia)
        self.assertEqual(fin.date(), dia)
        self.assertEqual(timezone.localtime(inicio).hour, 0)
        self.assertEqual(timezone.localtime(fin).hour, 23)


@override_settings(TIME_ZONE='America/Havana')
class IpbStockInicialNegativoTest(TestCase):
    """Caso PRD-0361: inicial -21, +10 entradas, deuda 4, final -15.

    El stock vivo del producto es 15; el IPB debe reanclar el inicial a 9
    para que el final cuadre con la existencia real.
    """

    def setUp(self):
        self.user = User.objects.create_user(username='ipb_negativo', password='x')
        self.producto = Producto.objects.create(
            nombre='Arroz PRD-0361', unidad_medida='unidades',
            precio_compra=Decimal('1010'), precio_venta=Decimal('1200'),
            stock=Decimal('15'),
        )

    def test_ipb_reancla_inicial_negativo_al_stock_vivo(self):
        hoy = timezone.localdate()
        deudor = Deudor.objects.create(nombre='Deudor IPB')
        Deuda.objects.create(
            numero_deuda=Deuda.generar_numero(), deudor=deudor,
            tipo='producto', producto=self.producto,
            cantidad=4, cantidad_base=4,
            precio_unitario=Decimal('1200'), monto=Decimal('4800'),
            registrada_por=self.user,
        )
        EntradaProducto.objects.create(
            numero_entrada='ENT-PRD0361-1', producto=self.producto,
            cantidad=Decimal('10'), costo_unitario=Decimal('1010'),
        )
        InventarioDiario.objects.create(
            fecha=hoy, producto=self.producto,
            stock_inicial=Decimal('-21'), entradas=Decimal('0'),
            ventas=Decimal('0'), stock_final=Decimal('-21'),
        )

        _sincronizar_inventario_dia(hoy)

        inv = InventarioDiario.objects.get(fecha=hoy, producto=self.producto)
        self.assertEqual(inv.stock_inicial, Decimal('9'))
        self.assertEqual(inv.stock_final, Decimal('15'))

        datos = _obtener_datos_ipb(hoy)
        fila = [r for r in datos['reporte'] if r['producto'].pk == self.producto.pk][0]
        self.assertEqual(fila['stock_inicial'], Decimal('9'))
        self.assertEqual(fila['stock_final'], Decimal('15'))
        self.assertEqual(fila['en_deuda'], Decimal('4'))

    def test_ipb_no_reescribe_el_historial_cerrado(self):
        ayer = timezone.localdate() - timedelta(days=1)
        inv = InventarioDiario.objects.create(
            fecha=ayer, producto=self.producto,
            stock_inicial=Decimal('-21'), entradas=Decimal('0'),
            ventas=Decimal('0'), stock_final=Decimal('-21'), cerrado=True,
        )
        _sincronizar_inventario_dia(ayer)
        inv.refresh_from_db()
        self.assertEqual(inv.stock_final, Decimal('-21'))


@override_settings(TIME_ZONE='America/Havana')
class DashboardGananciasTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='dash_dia_local', password='x')
        PerfilUsuario.objects.filter(user=self.user).update(rol='admin')
        self.producto = Producto.objects.create(
            nombre='Producto Dashboard Dia',
            unidad_medida='unidades',
            precio_compra=Decimal('10'),
            precio_venta=Decimal('25'),
            stock=Decimal('50'),
        )
        ahora = timezone.now()
        venta = Venta.objects.create(
            numero_venta='VTA-DASH-DIA-1', cajero=self.user,
            subtotal=Decimal('25'), total=Decimal('25'),
            metodo_pago='efectivo', monto_recibido=Decimal('25'),
        )
        Venta.objects.filter(pk=venta.pk).update(fecha_venta=ahora)
        DetalleVenta.objects.create(
            venta=venta, producto=self.producto,
            cantidad=1, cantidad_base=1,
            precio_unitario=Decimal('25'), subtotal=Decimal('25'),
            costo_unitario_base=Decimal('10'),
        )
        self.client.login(username='dash_dia_local', password='x')

    def test_dashboard_muestra_tarjeta_de_ganancias_del_dia(self):
        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ganancias del Día')
        self.assertContains(response, '15.00')

    def test_dashboard_no_depende_de_la_hora_del_servidor(self):
        # Un servidor en UTC (PythonAnywhere) da la madrugada del día
        # siguiente mientras en Cuba todavía es el día de la venta.
        dia = timezone.localdate()
        hora_utc_falsa = datetime.combine(dia + timedelta(days=1), time(1, 0))
        with patch('core.views.ahora_servidor', return_value=hora_utc_falsa):
            response = self.client.get(reverse('core:dashboard'))
        self.assertContains(response, '15.00')
