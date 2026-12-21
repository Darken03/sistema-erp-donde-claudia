"""Tema navideño temporal del POS (vuelve al normal el 04/01/2027)."""
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .context_processors import tema_navidad
from .models import Empleado, PerfilUsuario, Turno


class TemaNavidadTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='cajeroNav', password='x')
        PerfilUsuario.objects.filter(user=self.user).update(rol='cajero')
        self.user.refresh_from_db()
        self.empleado = Empleado.objects.create(
            user=self.user, salario=0, activo=True)
        Turno.objects.create(empleado=self.empleado)

    def test_activo_antes_de_la_fecha_limite(self):
        hasta = timezone.localdate() + timedelta(days=1)
        with override_settings(
                TEMA_NAVIDAD_DESDE=None, TEMA_NAVIDAD_HASTA=hasta):
            self.assertTrue(tema_navidad(None)['es_navidad'])

    def test_inactivo_el_mismo_dia_limite_y_despues(self):
        hoy = timezone.localdate()
        with override_settings(
                TEMA_NAVIDAD_DESDE=None, TEMA_NAVIDAD_HASTA=hoy):
            self.assertFalse(tema_navidad(None)['es_navidad'])
        with override_settings(
                TEMA_NAVIDAD_DESDE=None,
                TEMA_NAVIDAD_HASTA=hoy - timedelta(days=1)):
            self.assertFalse(tema_navidad(None)['es_navidad'])

    def test_configuracion_de_limite_es_4_de_enero_de_2027(self):
        from django.conf import settings
        self.assertEqual(settings.TEMA_NAVIDAD_HASTA, date(2027, 1, 4))

    @override_settings(
        TEMA_NAVIDAD_DESDE=None,
        TEMA_NAVIDAD_HASTA=timezone.localdate() + timedelta(days=1))
    def test_pos_carga_estilo_y_guirnalda_cuando_esta_activo(self):
        self.client.login(username='cajeroNav', password='x')
        r = self.client.get(reverse('core:pos'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'navidad-pos.css')
        self.assertContains(r, 'navidad-pos.js')
        self.assertContains(r, '🎄')

    @override_settings(
        TEMA_NAVIDAD_DESDE=None,
        TEMA_NAVIDAD_HASTA=timezone.localdate() - timedelta(days=1))
    def test_pos_usa_estilo_normal_cuando_termina_el_tema(self):
        self.client.login(username='cajeroNav', password='x')
        r = self.client.get(reverse('core:pos'))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'navidad-pos.css')
        self.assertNotContains(r, 'nav-garland')
