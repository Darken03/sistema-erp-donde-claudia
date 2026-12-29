"""Regresión: chat admin ↔ cajeras y notificaciones nativas de la app.

- Cada cajera tiene una conversación privada con el administrador.
- Las notificaciones flotantes con el tono del dispositivo se disparan
  desde la app Android vía el puente BizMasterApp.notificar(...).
"""
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (ConversacionChat, Empleado, MensajeChat,
                     PerfilUsuario, Turno)

BASE = Path(settings.BASE_DIR)


def _usuario(username, rol='cajero'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    return u


class ChatTest(TestCase):
    def setUp(self):
        self.admin = _usuario('chat_admin', 'admin')
        self.cajera = _usuario('chat_cajera', 'cajero')
        self.otra = _usuario('chat_otra', 'cajero')
        Empleado.objects.create(user=self.cajera, salario=0, activo=True)
        Turno.objects.create(empleado=Empleado.objects.get(user=self.cajera), abierto=True)

    def _post(self, url, data, usuario=None):
        if usuario:
            self.client.login(username=usuario.username, password='x12345')
        import json
        return self.client.post(url, data=json.dumps(data), content_type='application/json')

    def test_cajera_envia_y_admin_recibe_notificacion(self):
        self.client.login(username='chat_cajera', password='x12345')
        r = self._post(reverse('core:chat_api'), {'texto': 'Hola, necesito cambio'})
        self.assertEqual(r.status_code, 200)
        conv_id = r.json()['mensaje']['conversacion_id']
        self.assertEqual(MensajeChat.objects.count(), 1)

        self.client.login(username='chat_admin', password='x12345')
        n = self.client.get(reverse('core:chat_notificaciones')).json()
        self.assertTrue(n['hay'])
        self.assertIn('necesito cambio', n['texto'])
        api = self.client.get(reverse('core:chat_api')).json()
        self.assertEqual(api['total_no_leidos'], 1)
        self.assertEqual(len(api['conversaciones']), 1)
        self.assertEqual(len(api['cajeras']), 2)

        # Marcar leído → desaparece la notificación.
        r = self.client.post(reverse('core:chat_marcar_leido'),
                             {'conversacion_id': conv_id})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self.client.get(reverse('core:chat_notificaciones')).json()['hay'])

    def test_admin_responde_y_cajera_recibe_notificacion(self):
        self.client.login(username='chat_admin', password='x12345')
        r = self._post(reverse('core:chat_api'),
                       {'cajera_id': self.cajera.pk, 'texto': 'Ok, baja a caja'})
        self.assertEqual(r.status_code, 200)
        self.client.login(username='chat_cajera', password='x12345')
        n = self.client.get(reverse('core:chat_notificaciones')).json()
        self.assertTrue(n['hay'])
        self.assertIn('baja a caja', n['texto'])
        api = self.client.get(reverse('core:chat_api')).json()
        self.assertEqual(api['total_no_leidos'], 1)
        self.assertEqual(len(api['conversaciones']), 1)

    def test_cajeras_aparecen_como_contactos_sin_conversacion(self):
        """El admin ve TODAS las cajeras en la lista, aunque nunca se le
        haya escrito: sin conversación salen como contactos."""
        self.client.login(username='chat_admin', password='x12345')
        api = self.client.get(reverse('core:chat_api')).json()
        nombres = {c['nombre'] for c in api['cajeras_sin_conversacion']}
        self.assertIn(self.cajera.username, nombres)
        self.assertIn(self.otra.username, nombres)
        # Al escribirle a una, deja de ser contacto y pasa a conversación.
        self._post(reverse('core:chat_api'),
                   {'cajera_id': self.cajera.pk, 'texto': 'Hola'})
        api = self.client.get(reverse('core:chat_api')).json()
        self.assertEqual(len(api['conversaciones']), 1)
        self.assertEqual(len(api['cajeras_sin_conversacion']), 1)

    def test_widget_toma_csrf_de_la_cookie(self):
        """Sin formulario en la página el POST daba 403: el token CSRF
        debe leerse de la cookie y garantizarse con {% csrf_token %}."""
        self.client.login(username='chat_admin', password='x12345')
        html = self.client.get(reverse('core:chat')).content.decode()
        self.assertIn('csrftoken=([^;]+)', html)     # lee la cookie
        self.assertIn('name="csrfmiddlewaretoken"', html)  # garantiza la cookie
        self.assertIn('tokenCsrf()', html)

    def test_no_se_trocan_los_mensajes_entre_conversaciones(self):
        """Regresión: al elegir un contacto nuevo, el panel NO debe
        mostrar la conversación más reciente, ni el sondeo debe saltar
        de conversación mientras se escribe (los mensajes del otro chat
        aparecían mezclados a la derecha)."""
        self.client.login(username='chat_admin', password='x12345')
        html = self.client.get(reverse('core:chat')).content.decode()
        # Sin «fallback» ciego a la conversación más reciente:
        self.assertNotIn('|| convs[0] || null', html)
        # El fallback solo aplica sin contacto nuevo elegido:
        self.assertIn('if (!activa && !cajeraPendiente && convs.length)', html)
        # El sondeo nunca pisa la elección del usuario:
        self.assertIn('if (convActual == null && !cajeraPendiente', html)

    def test_mas_de_100_mensajes_muestra_los_recientes(self):
        """Regresión: el API devolvía los PRIMEROS 100 mensajes; al pasar
        ese tope los nuevos dejaban de aparecer (vista congelada en los
        viejos: los chats parecían trocarse). Debe devolver los ÚLTIMOS
        100, con los lados propio/otro alternando para cada lector."""
        conv = ConversacionChat.objects.create(
            cajera=self.cajera, cajera_nombre='Cajera')
        for i in range(105):
            MensajeChat.objects.create(
                conversacion=conv,
                remitente=(self.admin if i % 2 == 0 else self.cajera),
                remitente_nombre=('Admin' if i % 2 == 0 else 'Cajera'),
                texto='Mensaje %d' % i)

        self.client.login(username='chat_admin', password='x12345')
        msgs = self.client.get(reverse('core:chat_api')).json()['conversaciones'][0]['mensajes']
        self.assertEqual(len(msgs), 100)
        # El MÁS RECIENTE (el 104) debe estar; el más viejo (0) ya no.
        self.assertEqual(msgs[-1]['texto'], 'Mensaje 104')
        self.assertEqual(msgs[0]['texto'], 'Mensaje 5')
        # Lados correctos para el admin: los suyos propios a la derecha.
        self.assertTrue(msgs[-1]['propio'])      # 104 = par = admin
        self.assertFalse(msgs[-2]['propio'])    # 103 = impar = cajera

        self.client.login(username='chat_cajera', password='x12345')
        msgs = self.client.get(reverse('core:chat_api')).json()['conversaciones'][0]['mensajes']
        self.assertEqual(len(msgs), 100)
        # Lados INVERTIDOS para la cajera: el mismo mensaje 104 a su izquierda.
        self.assertFalse(msgs[-1]['propio'])
        self.assertTrue(msgs[-2]['propio'])

    def test_palomitas_enviado_entregado_y_leido(self):
        """✓ enviado · ✓✓ gris entregado (el otro descargó) · ✓✓ azul leído."""
        conv = ConversacionChat.objects.create(
            cajera=self.cajera, cajera_nombre='Cajera')

        # 1) Admin escribe → estado inicial: enviado (nadie ha descargado).
        self.client.login(username='chat_admin', password='x12345')
        r = self._post(reverse('core:chat_api'),
                       {'conversacion_id': conv.pk, 'texto': 'Hola cajera'})
        self.assertEqual(r.json()['mensaje']['estado'], 'enviado')

        # 2) La cajera abre su chat (descarga) → el admin ya ve «entregado».
        self.client.login(username='chat_cajera', password='x12345')
        self.client.get(reverse('core:chat_api'))
        self.client.login(username='chat_admin', password='x12345')
        api = self.client.get(reverse('core:chat_api')).json()
        self.assertEqual(api['conversaciones'][0]['mensajes'][0]['estado'],
                         'entregado')

        # 3) La cajera marca leído → el admin ve ✓✓ azul (leído).
        self.client.login(username='chat_cajera', password='x12345')
        self.client.post(reverse('core:chat_marcar_leido'),
                         {'conversacion_id': conv.pk})
        self.client.login(username='chat_admin', password='x12345')
        api = self.client.get(reverse('core:chat_api')).json()
        self.assertEqual(api['conversaciones'][0]['mensajes'][0]['estado'],
                         'leido')

    def test_widget_renderiza_palomitas(self):
        self.client.login(username='chat_admin', password='x12345')
        html = self.client.get(reverse('core:chat')).content.decode()
        self.assertIn("m.estado === 'leido'", html)
        self.assertIn("m.estado === 'entregado'", html)
        self.assertIn('bi-check2-all', html)
        self.assertIn('bi-check2"', html)  # ✓ simple = enviado

    def test_cajera_no_puede_escribir_en_otra_conversacion(self):
        conv = ConversacionChat.objects.create(
            cajera=self.otra, cajera_nombre='Otra')
        self.client.login(username='chat_cajera', password='x12345')
        r = self._post(reverse('core:chat_api'),
                       {'conversacion_id': conv.pk, 'texto': 'infiltrado'})
        self.assertEqual(r.status_code, 403)
        r = self._post(reverse('core:chat_api'), {'texto': 'solo la mia'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(conv.mensajes.count(), 0)

    def test_botones_en_admin_y_pos(self):
        self.client.login(username='chat_admin', password='x12345')
        html = self.client.get(reverse('core:dashboard')).content.decode()
        self.assertIn('class="chat-fab"', html)  # flotante derecha abajo
        self.assertIn('BizMasterApp.notificar', html)
        self.assertIn(reverse('core:chat_api'), html)
        pos = self.client.get(reverse('core:pos')).content.decode()
        self.assertIn('class="chat-pos-btn"', pos)  # barra inferior izquierda
        self.assertIn('id="chatAbrir"', pos)
        # Regresión: el ADMIN también ve el listado de chats/contactos
        # dentro del POS (antes el sidebar solo existía fuera del POS).
        self.assertIn('id="chatSidebar"', pos)
        self.assertIn('id="chatLista"', pos)
        pagina = self.client.get(reverse('core:chat')).content.decode()
        self.assertIn('data-abrir="1"', pagina)

    def test_app_tiene_permiso_y_puente_de_notificaciones(self):
        java = (BASE / 'erp-app/app/src/main/java/com/dondeclau/erp/MainActivity.java').read_text(encoding='utf-8')
        manifest = (BASE / 'erp-app/app/src/main/AndroidManifest.xml').read_text(encoding='utf-8')
        self.assertIn('"BizMasterApp"', java)
        self.assertIn('@JavascriptInterface', java)
        self.assertIn('Notification.DEFAULT_SOUND', java)
        self.assertIn('IMPORTANCE_HIGH', java)
        self.assertIn('POST_NOTIFICATIONS', manifest)
