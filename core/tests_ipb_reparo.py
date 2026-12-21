"""Regresiones del corrector de stocks negativos del IPB."""
from datetime import timedelta
from decimal import Decimal as D

from django.test import TestCase, override_settings
from django.utils import timezone

from .ipb_utils import reconstruir
from .models import InventarioDiario, Producto
from .views import _sincronizar_inventario_dia


@override_settings(TIME_ZONE='America/Havana')
class ReparoIpbNegativoTest(TestCase):
    def setUp(self):
        self.producto = Producto.objects.create(
            nombre='Producto IPB Negativo', unidad_medida='unidades',
            precio_compra=D('10'), precio_venta=D('20'), stock=D('7'))

    def test_reconstruye_cadena_aun_con_dias_cerrados(self):
        hoy = timezone.localdate()
        for n, ini in enumerate((D('-7'), D('-7'), D('-2'))):
            fecha = hoy - timedelta(days=2 - n)
            InventarioDiario.objects.create(
                fecha=fecha, producto=self.producto,
                stock_inicial=ini, entradas=D('0'), ventas=D('0'),
                stock_final=ini, cerrado=True)
        cambios, aplicados = reconstruir(self.producto, aplicar=True)
        self.assertEqual(len(cambios), 3)
        self.assertEqual(aplicados, 3)
        for inv in InventarioDiario.objects.filter(producto=self.producto):
            self.assertEqual(inv.stock_inicial, D('7'))
            self.assertEqual(inv.stock_final, D('7'))

    def test_simulacion_no_escribe(self):
        hoy = timezone.localdate()
        InventarioDiario.objects.create(
            fecha=hoy, producto=self.producto,
            stock_inicial=D('-7'), entradas=D('0'), ventas=D('0'),
            stock_final=D('-7'))
        cambios, aplicados = reconstruir(self.producto, aplicar=False)
        self.assertEqual(aplicados, 0)
        self.assertEqual(cambios[0]['inicial'], D('7'))
        self.assertEqual(
            InventarioDiario.objects.get(fecha=hoy).stock_inicial, D('-7'))

    def test_sincronizar_dia_pasado_reancla_negativo(self):
        ayer = timezone.localdate() - timedelta(days=1)
        InventarioDiario.objects.create(
            fecha=ayer, producto=self.producto,
            stock_inicial=D('-2'), entradas=D('0'), ventas=D('0'),
            stock_final=D('-2'))
        _sincronizar_inventario_dia(ayer)
        inv = InventarioDiario.objects.get(fecha=ayer, producto=self.producto)
        self.assertEqual(inv.stock_inicial, D('7'))
        self.assertEqual(inv.stock_final, D('7'))
