"""Apps Android: página pública de descargas y página protegida.

- /apps/           → público (clientes): APKs de media/apps/cliente/.
- /apps-internas/  → solo admins: APKs de media/apps/administrativas/.
- Las páginas listan solas lo que se suba al servidor por cPanel.
- Descargas con Content-Type de Android y protección contra rutas raras.
"""
import os
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import PerfilUsuario


def _usuario(username, rol='admin'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    return u


class AppsDescargasTest(TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='bizm_apps_')
        os.makedirs(os.path.join(self.tmp, 'apps', 'cliente'), exist_ok=True)
        os.makedirs(os.path.join(self.tmp, 'apps', 'administrativas'), exist_ok=True)
        # MEDIA_ROOT apunta a la carpeta temporal: no ensucia media/.
        override = override_settings(MEDIA_ROOT=self.tmp)
        override.enable()
        self.addCleanup(override.disable)
        self.admin = _usuario('apps_admin')
        self.cajero = _usuario('apps_cajero', 'cajero')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _subir(self, tipo, nombre, contenido=b'APK-DE-PRUEBA'):
        ruta = os.path.join(self.tmp, 'apps', tipo, nombre)
        with open(ruta, 'wb') as f:
            f.write(contenido)
        return ruta

    def test_pagina_publica_vacia_y_sin_login(self):
        r = self.client.get(reverse('core:apps_cliente'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Descarga nuestra app')
        self.assertContains(r, 'disponible muy pronto')

    def test_pagina_publica_lista_apk_y_la_sirve(self):
        self._subir('cliente', 'tienda-donde-clau-1.0.apk')
        r = self.client.get(reverse('core:apps_cliente'))
        self.assertContains(r, 'Tienda Donde Clau')
        self.assertContains(r, 'Versión 1.0')
        self.assertContains(r, 'Descargar APK')
        # QR con la URL completa de descarga.
        self.assertContains(r, 'api.qrserver.com')
        # Descarga: tipo Android, adjunto y contenido intacto.
        r = self.client.get(reverse('core:apps_cliente_descargar',
                                     args=['tienda-donde-clau-1.0.apk']))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/vnd.android.package-archive')
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(b''.join(r.streaming_content), b'APK-DE-PRUEBA')

    def test_descarga_rechaza_archivos_raros(self):
        self._subir('cliente', 'app.apk')
        for malo in ('noexiste.apk', 'app.txt'):
            with self.subTest(nombre=malo):
                r = self.client.get(
                    reverse('core:apps_cliente_descargar', args=[malo]))
                self.assertEqual(r.status_code, 404, malo)
        # Rutas relativas: el enrutador ni siquiera las acepta.
        r = self.client.get('/apps/descargar/../app.apk/')
        self.assertEqual(r.status_code, 404)

    def test_pagina_administrativa_protegida(self):
        url = reverse('core:apps_admin')
        # Anónimo → login; cajero → POS.
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username='apps_cajero', password='x12345')
        self.assertEqual(self.client.get(url).status_code, 302)
        # Admin → 200 con la app interna y la de clientes juntas.
        self._subir('administrativas', 'bizmaster-erp-1.0.apk')
        self._subir('cliente', 'tienda-donde-clau-1.0.apk')
        self.client.login(username='apps_admin', password='x12345')
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Bizmaster Erp')
        self.assertContains(r, 'Tienda Donde Clau')  # también lista la pública
        self.assertContains(r, 'administrativas/')

    def test_descarga_administrativa_solo_para_admins(self):
        self._subir('administrativas', 'bizmaster-erp-1.0.apk')
        url = reverse('core:apps_admin_descargar', args=['bizmaster-erp-1.0.apk'])
        # Anónimo y cajero no pueden; admin sí.
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username='apps_cajero', password='x12345')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username='apps_admin', password='x12345')
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/vnd.android.package-archive')

    def test_boton_de_apps_dentro_de_configuracion(self):
        self.client.login(username='apps_admin', password='x12345')
        # El botón vive en Configuración, no en el menú lateral.
        r = self.client.get(reverse('core:configuracion'))
        self.assertContains(r, reverse('core:apps_admin'))
        self.assertContains(r, 'Apps del negocio')
        r = self.client.get(reverse('core:dashboard'))
        self.assertNotContains(r, 'href="/apps-internas/"')
