"""Calendario de temáticas automáticas en store, POS y administración."""
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Empleado, PerfilUsuario, Turno
from .temas import TEMA_NORMAL, tema_actual


class CalendarioTemasTest(TestCase):
    def test_navidad_termina_el_3_de_enero_de_2027(self):
        from django.conf import settings
        self.assertEqual(settings.TEMA_NAVIDAD_HASTA, date(2027, 1, 4))
        for dia in ('2026-12-23', '2026-12-31', '2027-01-02', '2027-01-03'):
            self.assertEqual(tema_actual(date.fromisoformat(dia))['clave'],
                             'navidad')
        self.assertEqual(tema_actual(date(2027, 1, 4))['clave'], '')
        self.assertFalse(tema_actual(date(2027, 1, 4))['activo'])

    def test_rangos_de_tres_dias_antes_y_despues(self):
        casos = [
            ('2027-02-11', 'san_valentin'),  # 3 días antes
            ('2027-02-17', 'san_valentin'),  # 3 días después
            ('2027-05-07', 'dia_madres'),
            ('2027-05-13', 'dia_madres'),
            ('2026-11-05', 'dia_muertos'),
            ('2026-11-06', ''),
            ('2027-06-01', 'dia_nino'),
            ('2027-07-26', 'dia_rebelion'),
        ]
        for dia, esperado in casos:
            self.assertEqual(
                tema_actual(date.fromisoformat(dia))['clave'], esperado, dia)

    def test_festividades_del_calendario(self):
        casos = [
            ('2026-10-29', 'halloween'),
            ('2026-11-01', 'dia_muertos'),
            ('2026-11-26', 'accion_gracia'),
            ('2027-02-14', 'san_valentin'),
            ('2027-02-08', 'carnaval'),
            ('2027-03-29', 'semana_santa'),
            ('2027-05-09', 'dia_madres'),
            ('2027-06-01', 'dia_nino'),
            ('2027-07-15', ''),
        ]
        for dia, esperado in casos:
            self.assertEqual(
                tema_actual(date.fromisoformat(dia))['clave'], esperado, dia)

    def test_store_pos_y_admin_usan_el_tema_vigente(self):
        user = User.objects.create_user(username='temaCajero', password='x')
        PerfilUsuario.objects.filter(user=user).update(rol='cajero')
        user.refresh_from_db()
        empleado = Empleado.objects.create(user=user, salario=0, activo=True)
        Turno.objects.create(empleado=empleado)
        admin = User.objects.create_user(username='temaAdmin', password='x')
        PerfilUsuario.objects.filter(user=admin).update(rol='admin')
        admin.refresh_from_db()
        admin.is_staff = True
        admin.is_superuser = True
        admin.save()

        navidad = tema_actual(date(2026, 12, 23))
        normal = dict(TEMA_NORMAL)
        with mock.patch('core.context_processors.tema_actual', return_value=navidad):
            for url in (reverse('core:store'), reverse('core:store_buscar')):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, 'festivos.css')
                self.assertContains(r, 'festivo-garland')
                self.assertNotContains(r, 'festivo-bar')
                self.assertNotContains(r, 'Halloween')
            r = self.client.get(reverse('core:store'))
            self.assertContains(r, 'Especial Navidad')
            self.client.login(username='temaCajero', password='x')
            r = self.client.get(reverse('core:pos'))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'festivo-garland')
            self.assertContains(r, '🎄')
        self.client.logout()

        with mock.patch('core.context_processors.tema_actual', return_value=normal):
            r = self.client.get(reverse('core:store'))
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, 'festivo-bar')
            self.assertNotContains(r, 'festivo-garland')
            self.assertNotContains(r, 'Especial Navidad')
            self.assertNotContains(r, 'Halloween')
            self.client.login(username='temaAdmin', password='x')
            r = self.client.get(reverse('core:dashboard'))
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, 'festivo-bar')
