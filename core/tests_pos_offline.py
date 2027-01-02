"""Regresión: POS de emergencia offline (APK sin servidor) → sync idempotente.

- Las ventas/fiados creados sin conexión se sincronizan con la MISMA
  lógica del POS online (stock se descuenta al sincronizar).
- `offline_id` único: reintentar jamás duplica ventas ni deudas.
- Fallo parcial: una venta con error no bloquea las demás y queda
  reportada para que la app la conserve en su cola.
"""
import json
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (
    Deuda, Deudor, Empleado, PerfilUsuario, Producto, Turno, Venta,
    VentaOfflineSync,
)


class PosOfflineSyncTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('posoff_cajero', password='x12345')
        PerfilUsuario.objects.filter(user=self.user).update(rol='cajero')
        self.emp = Empleado.objects.create(
            user=self.user, salario=0, activo=True)
        self.turno = Turno.objects.create(empleado=self.emp, abierto=True)
        self.prod = Producto.objects.create(
            nombre='Arroz Offline', unidad_medida='unidades',
            precio_compra=10, precio_venta=25, stock=D('10'))
        self.deudor = Deudor.objects.create(nombre='Ana', alias='Anita')
        self.client.login(username='posoff_cajero', password='x12345')

    def _post(self, ventas, turno_local=None):
        payload = {
            'turno_local': turno_local or {
                'numero': 'T-20270102-1', 'cajera': 'Ana',
                'abierto_en': '2027-01-02T10:00:00'},
            'ventas': ventas,
        }
        return self.client.post(
            reverse('core:pos_offline_sync'),
            data=json.dumps(payload), content_type='application/json')

    def _venta_efectivo(self, oid, cantidad=2, precio=25):
        return {
            'offline_id': oid, 'tipo': 'efectivo',
            'items': [{'id': self.prod.pk, 'cantidad': cantidad,
                       'presentacion_id': None}],
            'metodo_pago': 'efectivo',
            'monto_recibido': cantidad * precio, 'monto_transferencia': 0,
            'creado_en': '2027-01-02T10:05:00',
        }

    def test_sincroniza_venta_efectivo_y_descuenta_stock(self):
        r = self._post([self._venta_efectivo('OFF-001')])
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d['ok'])
        self.assertEqual(d['sincronizadas'], ['OFF-001'])
        self.assertEqual(d['ya_existentes'], [])
        self.assertEqual(d['errores'], {})
        self.assertEqual(d['turno_id'], self.turno.pk)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, D('8'))
        self.assertEqual(Venta.objects.count(), 1)
        sync = VentaOfflineSync.objects.get(offline_id='OFF-001')
        self.assertEqual(sync.venta, Venta.objects.first())
        self.assertEqual(sync.turno_local, 'T-20270102-1')

    def test_idempotencia_no_duplica_venta_ni_stock(self):
        v = self._venta_efectivo('OFF-IDEM')
        self._post([v])
        r = self._post([v])  # reintento de red / doble toque
        d = r.json()
        self.assertEqual(d['sincronizadas'], [])
        self.assertEqual(d['ya_existentes'], ['OFF-IDEM'])
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, D('8'))
        self.assertEqual(Venta.objects.count(), 1)
        self.assertEqual(VentaOfflineSync.objects.filter(offline_id='OFF-IDEM').count(), 1)

    def test_sincroniza_fiado_con_deudor_existente_y_nuevo(self):
        fiado1 = {
            'offline_id': 'OFF-F1', 'tipo': 'fiado',
            'deudor_id': self.deudor.pk,
            'items': [{'producto_id': self.prod.pk, 'cantidad': 1,
                       'presentacion_id': None}],
            'motivo': 'Venta emergencia',
        }
        fiado2 = {
            'offline_id': 'OFF-F2', 'tipo': 'fiado',
            'deudor_nuevo': {'nombre': 'Berta', 'alias': 'Bertita'},
            'items': [{'producto_id': self.prod.pk, 'cantidad': 1,
                       'presentacion_id': None}],
            'motivo': 'Venta emergencia',
        }
        r = self._post([fiado1, fiado2])
        d = r.json()
        self.assertEqual(set(d['sincronizadas']), {'OFF-F1', 'OFF-F2'})
        self.assertEqual(d['errores'], {})
        self.assertTrue(Deudor.objects.filter(alias='Bertita').exists())
        self.assertEqual(Deuda.objects.count(), 2)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, D('8'))

    def test_fallo_parcial_no_bloquea_y_puede_reintentarse(self):
        malo = self._venta_efectivo('OFF-STOCK', cantidad=999)
        bueno = self._venta_efectivo('OFF-OK', cantidad=1)
        r = self._post([malo, bueno])
        d = r.json()
        self.assertEqual(d['sincronizadas'], ['OFF-OK'])
        self.assertIn('OFF-STOCK', d['errores'])
        self.assertIn('Stock insuficiente', d['errores']['OFF-STOCK'])
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, D('9'))
        # Al reponer stock, el reintento del fallido entra sin duplicar el bueno.
        self.prod.stock = D('1000')
        self.prod.save()
        r2 = self._post([malo, bueno])
        d2 = r2.json()
        self.assertEqual(d2['sincronizadas'], ['OFF-STOCK'])
        self.assertIn('OFF-OK', d2['ya_existentes'])
        self.assertEqual(Venta.objects.count(), 2)

    def test_abre_turno_si_no_habia_y_exige_login(self):
        Turno.objects.filter(pk=self.turno.pk).update(abierto=False)
        r = self._post([self._venta_efectivo('OFF-TURNO')])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['sincronizadas'], ['OFF-TURNO'])
        self.assertTrue(Turno.objects.filter(empleado=self.emp, abierto=True).exists())
        self.client.logout()
        r2 = self._post([self._venta_efectivo('OFF-ANON')])
        self.assertEqual(r2.status_code, 302)  # login_required


class ErpOfflineApkTest(TestCase):
    """El APK incluye el POS de emergencia y el puente nativo sin SDK."""

    def test_assets_offline_y_puente_presentes(self):
        import os
        from django.conf import settings as dj_settings
        base = os.path.join(dj_settings.BASE_DIR, 'erp-app', 'app', 'src', 'main')
        for rel in ('assets/offline/index.html', 'assets/offline/style.css',
                    'assets/offline/app.js', 'assets/offline/catalogo.js',
                    'java/com/dondeclau/erp/MainActivity.java'):
            ruta = os.path.join(base, rel.replace('/', os.sep))
            self.assertTrue(os.path.isfile(ruta), f'Falta {rel}')
            self.assertGreater(os.path.getsize(ruta), 100, rel)
        java = open(
            os.path.join(base, 'java', 'com', 'dondeclau', 'erp', 'MainActivity.java'),
            encoding='utf-8').read()
        self.assertIn('PosOfflineBridge', java)
        self.assertIn('file:///android_asset/offline/index.html', java)
        self.assertIn('postJson', java)
        self.assertIn('R.string.backup_url', java)       # fallback solo lectura
        strings = open(
            os.path.join(base, 'res', 'values', 'strings.xml'), encoding='utf-8').read()
        self.assertIn('https://dondeclau.pythonanywhere.com/', strings)
        app_js = open(
            os.path.join(base, 'assets', 'offline', 'app.js'), encoding='utf-8').read()
        self.assertIn('PosOfflineBridge', app_js)
        self.assertIn('/pos/offline/sync/', app_js)
        self.assertIn("pong === 'BACKUP'", app_js)

