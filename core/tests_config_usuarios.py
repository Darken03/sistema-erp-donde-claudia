"""Regresión: módulo Usuarios dentro de Configuración.

- Lista TODOS los usuarios del sistema con rol, estado y ventas.
- Desactivar un usuario de prueba: no puede entrar y DESAPARECE de los
  contactos y conversaciones del chat.
- Cambiar rol y contraseña. Nadie puede desactivarse a sí mismo.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Categoria, ConversacionChat, PerfilUsuario, Producto


def _usuario(username, rol='cajero', activo=True):
    u = User.objects.create_user(username=username, password='x12345',
                                 is_active=activo)
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    return u


class ConfigUsuariosTest(TestCase):
    def setUp(self):
        self.admin = _usuario('cfg_admin', 'admin')
        self.prueba = _usuario('cfg_prueba', 'cajero')
        self.client.login(username='cfg_admin', password='x12345')

    def _cfg(self):
        return reverse('core:configuracion') + '?tab=usuarios'

    def test_lista_todos_los_usuarios(self):
        r = self.client.get(self._cfg())
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('Usuarios del sistema', html)
        self.assertIn('cfg_admin', html)
        self.assertIn('cfg_prueba', html)
        self.assertIn('form_kind" value="usuarios_toggle', html)
        self.assertIn('form_kind" value="usuarios_password', html)

    def test_desactivar_usuario_de_prueba_lo_quita_del_chat(self):
        # El usuario de prueba tiene una conversación con el admin.
        ConversacionChat.objects.create(
            cajera=self.prueba, cajera_nombre='Prueba')
        r = self.client.post(reverse('core:configuracion'), {
            'form_kind': 'usuarios_toggle', 'user_id': self.prueba.pk})
        self.assertEqual(r.status_code, 302)
        self.prueba.refresh_from_db()
        self.assertFalse(self.prueba.is_active)
        # Desaparece de contactos y de la lista de conversaciones.
        api = self.client.get(reverse('core:chat_api')).json()
        nombres = [c['nombre'] for c in api['conversaciones']]
        self.assertNotIn('cfg_prueba', nombres)
        self.assertEqual(api['cajeras_sin_conversacion'], [])
        # Reactivar lo devuelve al chat (la conversación guarda el nombre
        # snapshot 'Prueba').
        self.client.post(reverse('core:configuracion'), {
            'form_kind': 'usuarios_toggle', 'user_id': self.prueba.pk})
        api = self.client.get(reverse('core:chat_api')).json()
        nombres = [c['nombre'] for c in api['conversaciones']]
        self.assertIn('Prueba', nombres)

    def test_nadie_se_desactiva_a_si_mismo(self):
        r = self.client.post(reverse('core:configuracion'), {
            'form_kind': 'usuarios_toggle', 'user_id': self.admin.pk})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_cambiar_rol_y_contrasena(self):
        r = self.client.post(reverse('core:configuracion'), {
            'form_kind': 'usuarios_rol', 'user_id': self.prueba.pk,
            'rol': 'almacenero'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(PerfilUsuario.objects.get(
            user=self.prueba).rol, 'almacenero')
        # El admin no puede quitarse su propio rol.
        self.client.post(reverse('core:configuracion'), {
            'form_kind': 'usuarios_rol', 'user_id': self.admin.pk,
            'rol': 'cajero'})
        self.assertEqual(PerfilUsuario.objects.get(
            user=self.admin).rol, 'admin')
        # Cambio de contraseña y login con la nueva.
        self.client.post(reverse('core:configuracion'), {
            'form_kind': 'usuarios_password', 'user_id': self.prueba.pk,
            'password': 'nueva123'})
        self.client.logout()
        self.assertTrue(self.client.login(
            username='cfg_prueba', password='nueva123'))
        # Contraseña corta rechazada.
        self.client.login(username='cfg_admin', password='x12345')
        self.client.post(reverse('core:configuracion'), {
            'form_kind': 'usuarios_password', 'user_id': self.prueba.pk,
            'password': 'abc'})
        self.client.logout()
        self.assertFalse(self.client.login(
            username='cfg_prueba', password='abc'))

    def test_cajero_no_ve_el_modulo(self):
        self.client.logout()
        self.client.login(username='cfg_prueba', password='x12345')
        r = self.client.get(self._cfg())
        self.assertEqual(r.status_code, 302)  # requiere admin
