"""PWA de la tienda: app instalable en iPhone (y Android) sin SDK.

- /manifest.json con el nombre de la tienda, iconos y start_url /store/.
- Las páginas de la tienda traen los metas iOS, apple-touch-icon,
  splash screens y registran el service worker (/sw.js con scope '/').
- /apps/ explica cómo instalar en iPhone desde Safari.
- /static/offline.html es el respaldo sin conexión del SW.
"""
import os

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from .models import Categoria


class PwaTiendaTest(TestCase):
    def test_manifest_json_de_la_tienda(self):
        r = self.client.get(reverse('core:manifest_store'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/manifest+json')
        data = r.json()
        self.assertEqual(data['display'], 'standalone')
        self.assertEqual(data['start_url'], '/store/')
        self.assertEqual(data['scope'], '/')
        self.assertIn('Donde Clau', data['name'])
        self.assertGreaterEqual(len(data['icons']), 2)
        self.assertIn('maskable', str(data['icons']))

    def test_paginas_de_tienda_traen_meta_ios_y_sw(self):
        cat = Categoria.objects.create(nombre='PwaCat', visible_store=True)
        urls = (
            reverse('core:store'),
            reverse('core:store_buscar'),
            reverse('core:store_categoria', args=[cat.pk]),
        )
        for url in urls:
            with self.subTest(url=url):
                html = self.client.get(url).content.decode()
                self.assertIn('apple-mobile-web-app-capable', html)
                self.assertIn('apple-touch-icon', html)
                self.assertIn(reverse('core:manifest_store'), html)
                self.assertIn("serviceWorker.register('/sw.js')", html)
                self.assertIn('apple-touch-startup-image', html)

    def test_sw_se_sirve_desde_la_raiz_con_scope_global(self):
        r = self.client.get('/sw.js')
        self.assertEqual(r.status_code, 200)
        self.assertIn('javascript', r['Content-Type'])
        # Sin este encabezado el SW quedaría atrapado en /sw.js y no
        # podría cachear /store/ (regla de scope de los service workers).
        self.assertEqual(r['Service-Worker-Allowed'], '/')
        cuerpo = r.content.decode()
        self.assertIn('addEventListener', cuerpo)
        self.assertIn('offline.html', cuerpo)

    def test_offline_ya_hay_pagina_de_respaldo(self):
        ruta = os.path.join(settings.BASE_DIR, 'static', 'offline.html')
        self.assertTrue(os.path.isfile(ruta))

    def test_apps_explica_como_instalar_en_iphone(self):
        r = self.client.get(reverse('core:apps_cliente'))
        self.assertContains(r, '¿Tienes iPhone')
        self.assertContains(r, 'Añadir a pantalla de inicio')
        self.assertContains(r, reverse('core:store'))
        # La sección Android sigue presente y clara.
        self.assertContains(r, 'Descargar APK')
        self.assertContains(r, 'en Android (APK)')
