"""Listado imprimible de productos por categoría con stocks e imagen."""
import tempfile
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    Almacen, AlmacenStock, Categoria, PerfilUsuario, Producto,
)

PNG_1X1 = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00'
    b'\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ListadoProductosTest(TestCase):
    def setUp(self):
        admin = User.objects.create_user(username='adminList', password='x')
        PerfilUsuario.objects.filter(user=admin).update(rol='admin')
        admin.refresh_from_db()
        admin.is_staff = True
        admin.is_superuser = True
        admin.save()
        self.client.login(username='adminList', password='x')

        self.cat = Categoria.objects.create(nombre='Bebidas')
        self.almacen = Almacen.objects.create(nombre='Almacén principal')
        self.producto = Producto.objects.create(
            nombre='Refresco prueba', codigo='PRD-LIST-1',
            categoria=self.cat, unidad_medida='unidades',
            precio_compra=D('10'), precio_venta=D('20'),
            stock=D('7'),
            imagen=SimpleUploadedFile('lista.png', PNG_1X1,
                                      content_type='image/png'))
        AlmacenStock.objects.create(
            producto=self.producto, almacen=self.almacen, cantidad=D('5'))

    def test_listado_agrupa_por_categoria_y_suma_stocks(self):
        r = self.client.get(reverse('core:productos_listado_imprimir'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Bebidas')
        self.assertContains(r, 'Refresco prueba')
        self.assertContains(r, 'Stock POS')
        self.assertContains(r, 'Stock Almacén')
        self.assertContains(r, self.producto.imagen.url)
        self.assertContains(r, '$10.00')
        self.assertContains(r, '$20.00')
        # stock total = 7 (POS) + 5 (almacén) = 12
        self.assertContains(r, '12.000')

    def test_filtro_por_categoria_y_almacen(self):
        r = self.client.get(reverse('core:productos_listado_imprimir'), {
            'categoria': self.cat.pk,
            'almacen': self.almacen.pk,
        })
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Refresco prueba')

        otra = Categoria.objects.create(nombre='Otros')
        r = self.client.get(reverse('core:productos_listado_imprimir'), {
            'categoria': otra.pk})
        self.assertNotContains(r, 'Refresco prueba')

    def test_valor_inventario_por_categoria_invertido_y_recuperar(self):
        # stock total 12: costo $10 (invertido $120) y precio $20 (recuperar $240)
        r = self.client.get(reverse('core:productos_listado_imprimir'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Invertido')
        self.assertContains(r, 'A recuperar')
        self.assertContains(r, 'Utilidad potencial')
        self.assertContains(r, '$120.00')  # invertido por producto y categoría
        self.assertContains(r, '$240.00')  # a recuperar por producto y categoría

    def test_resumen_de_la_categoria_filtrada(self):
        r = self.client.get(reverse('core:productos_listado_imprimir'), {
            'categoria': self.cat.pk})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Bebidas')
        self.assertContains(r, 'Invertido: <b class="val-inv">$120.00</b>')
        self.assertContains(r, 'A recuperar: <b class="val-rec">$240.00</b>')
        self.assertContains(r, 'Utilidad potencial: <b class="val-uti">$120.00</b>')

    def test_dashboard_tiene_boton_y_no_carga_la_tabla(self):
        r = self.client.get(reverse('core:dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Listado por categoría')
        self.assertNotContains(r, 'Existencias por Producto')
        self.assertNotContains(r, self.producto.imagen.url)
