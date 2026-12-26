"""Filtros de periodo del historial de arqueos (día/mes/año) en hora local.

Regresión: antes se usaba `fecha_cierre__date/__year/__month`, que en MySQL
se evalúa en UTC. Un turno cerrado a las 21:00 de La Habana ya es el día
siguiente en UTC y desaparecía del mes/año correcto (incluido el salto de
año). Ahora se filtra por rango local consciente de zona.
"""
from datetime import datetime
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Empleado, PerfilUsuario, Turno


def _usuario(username, rol='admin'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    u.refresh_from_db()
    return u


@override_settings(TIME_ZONE='America/Havana')
class ArqueosFiltroPeriodoTest(TestCase):
    def setUp(self):
        self.admin = _usuario('filtro_admin')
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        cajero = _usuario('filtro_cajero', 'cajero')
        self.empleado = Empleado.objects.create(
            user=cajero, salario=0, activo=True)
        self.client.login(username='filtro_admin', password='x12345')

    def _cerrar_en(self, local_dt, empleado=None):
        """Crea un turno cerrado con fecha_cierre en una hora LOCAL dada."""
        t = Turno.objects.create(empleado=empleado or self.empleado)
        aware = timezone.make_aware(local_dt)
        Turno.objects.filter(pk=t.pk).update(
            abierto=False, fecha_cierre=aware,
            total_ventas=D('0'), num_ventas=0)
        return t

    def test_cierre_nocturno_aparece_en_su_dia_y_mes_local(self):
        # 21:00 local del 30/11/2026 → 02:00 UTC del 01/12/2026.
        self._cerrar_en(datetime(2026, 11, 30, 21, 0))
        r = self.client.get(reverse('core:arqueos_admin'), {
            'periodo': 'dia', 'fecha': '2026-11-30'})
        self.assertContains(r, 'Historial del día 30/11/2026')
        self.assertContains(r, '30/11 21:00')
        r = self.client.get(reverse('core:arqueos_admin'), {
            'periodo': 'mes', 'fecha': '2026-11-15'})
        self.assertContains(r, 'Historial de noviembre de 2026')
        self.assertContains(r, '30/11 21:00')
        # El diciembre UTC no debe traerlo.
        r = self.client.get(reverse('core:arqueos_admin'), {
            'periodo': 'mes', 'fecha': '2026-12-15'})
        self.assertNotContains(r, '30/11 21:00')

    def test_cierre_de_fin_de_ano_aparece_en_su_ano_local(self):
        # 22:00 local del 31/12/2026 → 03:00 UTC del 01/01/2027.
        self._cerrar_en(datetime(2026, 12, 31, 22, 0))
        r = self.client.get(reverse('core:arqueos_admin'), {
            'periodo': 'ano', 'fecha': '2026-06-15'})
        self.assertContains(r, 'Historial del año 2026')
        self.assertContains(r, '31/12 22:00')
        r = self.client.get(reverse('core:arqueos_admin'), {
            'periodo': 'ano', 'fecha': '2027-06-15'})
        self.assertNotContains(r, '31/12 22:00')

    def test_periodo_todos_lista_todo_el_historial(self):
        self._cerrar_en(datetime(2026, 11, 30, 21, 0))
        self._cerrar_en(datetime(2027, 1, 5, 10, 0))
        r = self.client.get(reverse('core:arqueos_admin'),
                            {'periodo': 'todos'})
        self.assertContains(r, 'Historial de todos los arqueos')
        self.assertContains(r, '30/11 21:00')
        self.assertContains(r, '05/01 10:00')

    def test_filtro_por_empleado_dentro_del_periodo(self):
        otro = _usuario('filtro_otro', 'cajero')
        otro_emp = Empleado.objects.create(user=otro, salario=0, activo=True)
        self._cerrar_en(datetime(2026, 11, 20, 15, 0))
        self._cerrar_en(datetime(2026, 11, 21, 15, 0), empleado=otro_emp)
        r = self.client.get(reverse('core:arqueos_admin'), {
            'periodo': 'mes', 'fecha': '2026-11-10',
            'empleado': 'filtro_cajero'})
        self.assertContains(r, '20/11 15:00')
        self.assertNotContains(r, '21/11 15:00')
        r = self.client.get(reverse('core:arqueos_admin'), {
            'periodo': 'mes', 'fecha': '2026-11-10',
            'empleado': 'filtro_otro'})
        self.assertContains(r, '21/11 15:00')
        self.assertNotContains(r, '20/11 15:00')
