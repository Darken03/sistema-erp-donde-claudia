"""Regresión: la tienda se navega como app en el teléfono.

- Barra inferior fija estilo Facebook (Inicio · Categorías · Buscar ·
  Tendencias · Arriba) en las tres páginas de la tienda.
- Tab activo según la página.
- Fluidez: viewport-fit para notch, theme-color, CSS con safe-area,
  tap-highlight y feedback al tocar tarjetas.
"""
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from .models import Categoria, Producto

CSS = (Path(settings.BASE_DIR) / "static/css/store.css").read_text(encoding="utf-8")


class StoreBottomNavTest(TestCase):
    def setUp(self):
        self.cat = Categoria.objects.create(nombre='MovNav')
        Producto.objects.create(nombre='ProdMovNav', unidad_medida='unidades',
                                precio_compra=1, precio_venta=5,
                                stock=Decimal('3'), categoria=self.cat)

    def _paginas(self):
        return [
            ('inicio', reverse('core:store')),
            ('buscar', reverse('core:store_buscar')),
            ('categorias', reverse('core:store_categoria', args=[self.cat.pk])),
        ]

    def test_barra_inferior_en_todas_las_paginas(self):
        for _, url in self._paginas():
            with self.subTest(url=url):
                html = self.client.get(url).content.decode()
                self.assertIn('store-bottom-nav', html)
                self.assertIn('data-bn="categorias"', html)
                self.assertIn('data-bn="buscar"', html)
                self.assertIn('data-bn="arriba"', html)
                for label in ('Inicio', 'Categorías', 'Buscar', 'Tendencias', 'Arriba'):
                    self.assertIn('<span>' + label + '</span>', html)
                # Categorías abre el drawer móvil existente.
                self.assertIn("getElementById('navCatBtnM')", html)

    def test_tab_activo_por_pagina(self):
        esperado = {
            'inicio': 'href="/store/" class="bn-item active"',
            'buscar': 'data-bn="buscar" class="bn-item active"',
            'categorias': 'data-bn="categorias" class="bn-item active"',
        }
        for clave, url in self._paginas():
            with self.subTest(pagina=clave):
                html = self.client.get(url).content.decode()
                self.assertIn(esperado[clave], html)

    def test_meta_movil_y_fluidez(self):
        html = self.client.get(reverse('core:store')).content.decode()
        self.assertIn('viewport-fit=cover', html)
        self.assertIn('name="theme-color"', html)
        # El theme-color se sincroniza al alternar claro/oscuro.
        self.assertIn('sincronizarThemeColor', html)

    def test_css_de_la_barra_y_toques(self):
        self.assertIn('.store-bottom-nav', CSS)
        self.assertIn('@media (max-width:768px)', CSS)
        self.assertIn('safe-area-inset-bottom', CSS)
        self.assertIn('-webkit-tap-highlight-color:transparent', CSS)
        self.assertIn('overscroll-behavior-y:contain', CSS)
        self.assertIn('backdrop-filter:blur(14px)', CSS)
        self.assertIn('.product-card:active', CSS)

    def test_css_header_sencillo_y_drawer_a_pantalla_completa(self):
        # Header sencillo: la navegación del header se oculta en móvil
        # (la barra inferior ya la trae) pero drawer y backdrop siguen vivos.
        self.assertIn('.ml-nav-inner > a, .ml-nav-inner > .nav-dd, '
                      '.ml-nav-inner > .nav-m-btn, .ml-nav-inner > .count', CSS)
        # El desenfoque del header va en un ::before: el backdrop-filter en el
        # propio header atraparía el drawer fijo dentro de su altura.
        self.assertIn('.ml-header::before', CSS)
        self.assertNotIn('.ml-header { background:transparent; -webkit-backdrop-filter', CSS)
        # El drawer de categorías cubre toda la pantalla, sobre la barra inferior.
        self.assertIn('.nav-m-drawer { z-index:1320;', CSS)
        self.assertIn('.nav-m-backdrop { z-index:1310;', CSS)
        self.assertIn('.ml-row { flex-wrap:nowrap; padding:14px 12px;', CSS)  # header en 1 sola fila
        # Móvil minimal: solo logo + buscador + botón de modo oscuro.
        self.assertIn('.ml-brand > span { display:none; }', CSS)   # sin texto de nombre
        self.assertIn('.festivo-garland { display:none; }', CSS)   # sin guirnalda
        self.assertIn('.live { display:none; }', CSS)              # sin indicador live
        self.assertIn('scroll-margin-top:96px', CSS)

