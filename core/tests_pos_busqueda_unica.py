"""Regresión: el POS tiene UNA sola barra de búsqueda/escaneo.

- Escribir un nombre o SKU filtra la grilla (como siempre).
- Escribir/escanear un código de barras exacto y pulsar Enter (la pistola
  lo hace sola) añade el producto directo al carrito, sin filtrar.
- La búsqueda por texto también encuentra productos por código de barras.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from decimal import Decimal

from .models import Categoria, Empleado, PerfilUsuario, Producto, Turno


def _usuario(username, rol='cajero'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    u.refresh_from_db()
    return u


class PosBusquedaUnicaTest(TestCase):
    def setUp(self):
        self.cajero = _usuario('busq_cajero')
        self.empleado = Empleado.objects.create(user=self.cajero, salario=0, activo=True)
        Turno.objects.create(empleado=self.empleado, abierto=True)
        self.cat = Categoria.objects.create(nombre='General')
        self.prod = Producto.objects.create(
            nombre='Café Bustelo', codigo='SKU77', codigo_barras='7501234567890',
            unidad_medida='unidades', precio_compra=1, precio_venta=5,
            stock=Decimal('4'), categoria=self.cat)
        self.client.login(username='busq_cajero', password='x12345')

    def _buscar(self, q):
        r = self.client.post(reverse('core:pos_buscar'), {'q': q, 'categoria': ''})
        self.assertEqual(r.status_code, 200, r.content)
        return [p['id'] for p in r.json()['productos']]

    def test_buscar_encuentra_por_nombre_sku_y_codigo_barras(self):
        self.assertIn(self.prod.pk, self._buscar('bustelo'))          # nombre (sin tilde)
        self.assertIn(self.prod.pk, self._buscar('SKU77'))            # SKU
        self.assertIn(self.prod.pk, self._buscar('7501234567890'))    # código de barras
        self.assertNotIn(self.prod.pk, self._buscar('no-existe-xyz'))

    def test_escanear_codigo_exacto_devuelve_producto_para_el_carrito(self):
        r = self.client.post(reverse('core:pos_buscar_codigo'),
                             {'codigo': '7501234567890'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['producto']['id'], self.prod.pk)
        # Código que no es de barras: 404 y el POS lo trata como filtro.
        r = self.client.post(reverse('core:pos_buscar_codigo'), {'codigo': 'SKU77'})
        self.assertEqual(r.status_code, 404)

    def test_pos_tiene_una_sola_barra_sin_scanner_input(self):
        r = self.client.get(reverse('core:pos'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        # La barra de escaneo separada desapareció.
        self.assertNotIn('scannerInput', html)
        self.assertNotIn('scannerBtn', html)
        self.assertNotIn('pos-scan-row', html)
        # La barra única avisa que el escaneo añade al carrito.
        self.assertIn('escanee un código de barras y se añade al carrito', html)
        # Enter en la barra única dispara el escaneo (exacto) o el filtro.
        self.assertIn("e.key === 'Enter'){ e.preventDefault(); procesarEscaneo(); }", html)
        self.assertIn('buscarProductos();', html)
