"""Categorías de la TIENDA (vitrina /store), independientes del ERP.

- Una categoría de tienda agrupa categorías del ERP (con sus hijas) y se
  muestra en /store con SU nombre: «Botellas Rafa» → «Botellas».
- Con alguna activa, la navegación de la tienda usa solo estas categorías;
  sin ninguna, la tienda vuelve al árbol clásico del ERP.
- La página de la categoría ERP mapeada redirige a la de la tienda.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (Categoria, CategoriaTienda, PerfilUsuario, Producto)


def _admin(username='catd_admin'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol='admin')
    return u


class CategoriaTiendaTest(TestCase):
    def setUp(self):
        _admin()
        self.erp = Categoria.objects.create(nombre='Botellas Rafa')
        self.erp_hija = Categoria.objects.create(nombre='Plasticos Rafa', padre=self.erp)
        self.otra = Categoria.objects.create(nombre='Carnes')
        self.p1 = Producto.objects.create(
            nombre='Botella Agua', unidad_medida='unidades',
            precio_compra=1, precio_venta=5, stock=Decimal('4'),
            categoria=self.erp)
        self.p2 = Producto.objects.create(
            nombre='Botella Refresco', unidad_medida='unidades',
            precio_compra=1, precio_venta=6, stock=Decimal('4'),
            categoria=self.erp)
        self.p3 = Producto.objects.create(
            nombre='Pomo Plastico', unidad_medida='unidades',
            precio_compra=1, precio_venta=3, stock=Decimal('2'),
            categoria=self.erp_hija)  # hija: entra por el subárbol
        self.p4 = Producto.objects.create(
            nombre='Chuleta', unidad_medida='lb',
            precio_compra=2, precio_venta=9, stock=Decimal('3'),
            categoria=self.otra)

    def _crear_tienda(self, nombre='Botellas', cats=None, activa=True):
        ct = CategoriaTienda.objects.create(
            nombre=nombre, icono='🍾', descripcion='Todo embotellado',
            activa=activa)
        ct.categorias.set(cats if cats is not None else [self.erp])
        return ct

    def test_sin_categorias_tienda_usa_arbol_erp(self):
        html = self.client.get(reverse('core:store')).content.decode()
        self.assertIn('Botellas Rafa', html)  # nombre ERP original

    def test_portada_navega_por_categorias_de_tienda(self):
        ct = self._crear_tienda()
        html = self.client.get(reverse('core:store')).content.decode()
        # La categoría de tienda sí, la del ERP no.
        self.assertIn('Botellas', html)
        self.assertNotIn('Botellas Rafa', html)
        # El menú apunta a la colección de la tienda.
        self.assertIn(reverse('core:store_categoria_tienda', args=[ct.pk]), html)
        # Descripción propia en la tarjeta destacada.
        self.assertIn('Todo embotellado', html)

    def test_pagina_de_coleccion_agrupa_subarbol_erp(self):
        ct = self._crear_tienda()
        r = self.client.get(reverse('core:store_categoria_tienda', args=[ct.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('<h1>Botellas</h1>', html)
        for nombre in ('Botella Agua', 'Botella Refresco', 'Pomo Plastico'):
            self.assertIn(nombre, html)  # hija del ERP incluida
        self.assertNotIn('Chuleta', html)  # fuera del mapeo
        self.assertNotIn('Botellas Rafa', html)  # nombre ERP oculto

    def test_coleccion_inactiva_da_404(self):
        ct = self._crear_tienda(activa=False)
        r = self.client.get(reverse('core:store_categoria_tienda', args=[ct.pk]))
        self.assertEqual(r.status_code, 404)

    def test_categoria_erp_mapeada_redirige_a_la_coleccion(self):
        ct = self._crear_tienda()
        url_erp = reverse('core:store_categoria', args=[self.erp.pk])
        url_tienda = reverse('core:store_categoria_tienda', args=[ct.pk])
        # La propia categoría y su hija (subárbol) redirigen.
        self.assertRedirects(self.client.get(url_erp), url_tienda, fetch_redirect_response=False)
        self.assertRedirects(
            self.client.get(reverse('core:store_categoria', args=[self.erp_hija.pk])),
            url_tienda, fetch_redirect_response=False)

    def test_buscador_agrupa_por_categoria_de_tienda(self):
        self._crear_tienda()
        r = self.client.get(reverse('core:store_buscar'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('Botellas', html)          # grupo de tienda
        self.assertNotIn('Botellas Rafa', html)  # sin nombres ERP
        self.assertIn('Otros', html)             # Carnes sin mapear

    def test_modal_de_producto_muestra_nombre_de_tienda(self):
        ct = self._crear_tienda()
        r = self.client.get(reverse('core:store_producto_api', args=[self.p1.pk]))
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d['categoria'], 'Botellas')
        self.assertNotIn('Rafa', d['categoria'] + d['categoria_padre'])
        self.assertIn(reverse('core:store_categoria_tienda', args=[ct.pk]),
                       d['categoria_url'])

    def test_admin_crea_edita_y_elimina(self):
        self.client.login(username='catd_admin', password='x12345')
        # Crear
        r = self.client.post(reverse('core:categoria_tienda_crear'), {
            'nombre': 'Lacteos', 'icono': '🥛', 'descripcion': 'Leche y más',
            'orden': '2', 'activa': 'on',
            'categorias': [str(self.otra.pk)],
        })
        self.assertEqual(r.status_code, 302)
        ct = CategoriaTienda.objects.get(nombre='Lacteos')
        self.assertEqual(list(ct.categorias.values_list('pk', flat=True)), [self.otra.pk])
        # La lista del módulo la muestra
        html = self.client.get(reverse('core:categoria_lista')).content.decode()
        self.assertIn('Lacteos', html)
        self.assertIn('Categorías de la tienda', html)
        # Editar
        r = self.client.post(reverse('core:categoria_tienda_editar', args=[ct.pk]), {
            'nombre': 'Lácteos', 'icono': '🥛', 'descripcion': 'Leche y más',
            'orden': '1', 'activa': 'on',
            'categorias': [str(self.otra.pk)],
        })
        self.assertEqual(r.status_code, 302)
        ct.refresh_from_db()
        self.assertEqual(ct.nombre, 'Lácteos')
        # Eliminar
        r = self.client.post(reverse('core:categoria_tienda_eliminar', args=[ct.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(CategoriaTienda.objects.filter(pk=ct.pk).exists())

    def test_cajero_no_administra_categorias_de_tienda(self):
        u = User.objects.create_user(username='catd_cajero', password='x12345')
        PerfilUsuario.objects.filter(user=u).update(rol='cajero')
        self.client.login(username='catd_cajero', password='x12345')
        r = self.client.get(reverse('core:categoria_tienda_crear'))
        self.assertEqual(r.status_code, 302)  # redirige (requiere admin)

    def test_tres_niveles_de_profundidad(self):
        """padre → hija → nieta agrupadas: los productos de TODAS salen."""
        nieta = Categoria.objects.create(nombre='NietaX', padre=self.erp_hija)
        Producto.objects.create(nombre='ProdNieta', unidad_medida='unidades',
                                precio_compra=1, precio_venta=5,
                                stock=Decimal('2'), categoria=nieta)
        ct = self._crear_tienda()  # mapea self.erp (el padre)
        html = self.client.get(
            reverse('core:store_categoria_tienda', args=[ct.pk])).content.decode()
        for n in ('Botella Agua', 'Pomo Plastico', 'ProdNieta'):
            self.assertIn(n, html)

    def test_nieta_mapeada_directamente_y_regla_de_visibilidad(self):
        nieta = Categoria.objects.create(nombre='NietaO', padre=self.erp_hija)
        Producto.objects.create(nombre='ProdNietaO', unidad_medida='unidades',
                                precio_compra=1, precio_venta=5,
                                stock=Decimal('2'), categoria=nieta)
        ct = CategoriaTienda.objects.create(nombre='SoloNieta', activa=True)
        ct.categorias.set([nieta])
        url = reverse('core:store_categoria_tienda', args=[ct.pk])
        self.assertIn('ProdNietaO',
                      self.client.get(url).content.decode())
        # Regla documentada: una categoría ERP oculta de la tienda no
        # aporta productos aunque esté agrupada.
        nieta.visible_store = False
        nieta.save()
        self.assertNotIn('ProdNietaO',
                         self.client.get(url).content.decode())

    def test_admin_marca_ocultas_y_lista_nietas(self):
        nieta = Categoria.objects.create(nombre='NietaAdmin', padre=self.erp_hija)
        self.erp_hija.visible_store = False
        self.erp_hija.save()
        self.client.login(username='catd_admin', password='x12345')
        # El picker de categorías agrupadas marca las ocultas con 🚫.
        r = self.client.get(reverse('core:categoria_tienda_crear'))
        self.assertContains(r, 'oculta en la tienda')
        # La tabla del ERP lista cualquier profundidad (nieta incluida)
        # y avisa de la oculta en rojo.
        r = self.client.get(reverse('core:categoria_lista'))
        self.assertContains(r, 'NietaAdmin')
        self.assertContains(r, 'No 🚫')
        self.assertContains(r, 'sus productos no salen en la tienda')
