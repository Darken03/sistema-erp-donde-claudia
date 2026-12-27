"""Regresión: el POS cobra desde un modal (carrito + teclado), no en el aside.

El carrito ocupa todo el lateral izquierdo; el botón «Cobrar» de la barra
inferior (y el móvil) abre #cobrarModal con los productos a la izquierda y
el teclado numérico + Efectivo/Transferencia a la derecha.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Categoria, Empleado, PerfilUsuario, Producto, Turno
from decimal import Decimal


def _usuario(username, rol='cajero'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    u.refresh_from_db()
    return u


class PosCobroModalTest(TestCase):
    def setUp(self):
        self.cajero = _usuario('cobro_cajero')
        self.empleado = Empleado.objects.create(user=self.cajero, salario=0, activo=True)
        Turno.objects.create(empleado=self.empleado, abierto=True)
        self.cat = Categoria.objects.create(nombre='Varios')
        Producto.objects.create(
            nombre='BotellaCobro', unidad_medida='unidades',
            precio_compra=1, precio_venta=5, stock=Decimal('4'),
            categoria=self.cat)
        self.client.login(username='cobro_cajero', password='x12345')

    def test_pos_cobra_por_modal_y_carrito_ocupa_el_lateral(self):
        r = self.client.get(reverse('core:pos'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        # El bloque de pago ya no vive en el carrito.
        self.assertNotIn('pos-pay-block', html)
        # El modal de cobro existe con las dos zonas.
        self.assertIn('id="cobrarModal"', html)
        self.assertIn('cobrar-left', html)
        self.assertIn('cobrar-right', html)
        self.assertIn('id="cobroItems"', html)
        self.assertIn('id="cobroTotal"', html)
        # Teclado y montos dentro del modal.
        self.assertIn('id="btnEfectivo"', html)
        self.assertIn('id="btnTransferencia"', html)
        self.assertIn('id="numpadTarget"', html)
        self.assertIn('id="resCambio"', html)
        self.assertIn('id="btnConfirmarCobro"', html)
        # Cobrar (barra inferior y móvil) abre el modal; confirmar procesa.
        self.assertIn('abrirCobro()" id="btnPagarBar"', html)
        self.assertIn('abrirCobro()" id="btnPagarM"', html)
        self.assertIn('procesarVenta()" id="btnConfirmarCobro"', html)
        # Atajo «Exacto» y Enter inteligente.
        self.assertIn('montoExacto()', html)
        self.assertIn('cobroModalVisible()', html)
