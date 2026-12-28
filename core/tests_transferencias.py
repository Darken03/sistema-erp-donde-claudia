"""Listado de declaraciones de transferencia de turnos cerrados."""
from datetime import datetime
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import ArqueoTurno, Empleado, PerfilUsuario, Turno


@override_settings(TIME_ZONE='America/Havana')
class TransferenciasListaTest(TestCase):
    def setUp(self):
        admin = User.objects.create_user(username='tr_admin', password='x12345')
        PerfilUsuario.objects.filter(user=admin).update(rol='admin')
        admin.refresh_from_db()
        admin.is_staff = True
        admin.is_superuser = True
        admin.save()
        cajero = User.objects.create_user(username='tr_cajero', password='x12345')
        PerfilUsuario.objects.filter(user=cajero).update(rol='cajero')
        cajero.refresh_from_db()
        self.emp = Empleado.objects.create(user=cajero, salario=0, activo=True)
        self.client.login(username='tr_admin', password='x12345')

    def _turno(self, local_dt, declarado, esperado, abierto=False):
        t = Turno.objects.create(
            empleado=self.emp, abierto=abierto,
            fecha_cierre=None if abierto else timezone.make_aware(local_dt))
        ArqueoTurno.objects.create(
            turno=t, estado='confirmado',
            contado_transferencia=D(str(declarado)),
            esperado_transferencia=D(str(esperado)))
        return t

    def test_solo_turnos_cerrados_y_filtros_por_periodo(self):
        # Cierre nocturno del 30/11 (UTC ya es 01/12).
        t1 = self._turno(datetime(2026, 11, 30, 21, 0), 16780, 16000)
        t2 = self._turno(datetime(2026, 12, 5, 10, 0), 8500, 8500)
        self._turno(datetime(2026, 12, 6, 12, 0), 999, 999, abierto=True)

        url = reverse('core:transferencias_lista')
        r = self.client.get(url, {'periodo': 'dia', 'fecha': '2026-11-30'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, f'<td>#{t1.pk}</td>')
        self.assertNotContains(r, f'<td>#{t2.pk}</td>')
        self.assertContains(r, '16780.00')
        self.assertContains(r, '+$780.00')

        r = self.client.get(url, {'periodo': 'mes', 'fecha': '2026-11-15'})
        self.assertContains(r, f'<td>#{t1.pk}</td>')
        self.assertNotContains(r, f'<td>#{t2.pk}</td>')

        r = self.client.get(url, {'periodo': 'ano', 'fecha': '2026-06-01'})
        self.assertContains(r, f'<td>#{t1.pk}</td>')
        self.assertContains(r, f'<td>#{t2.pk}</td>')
        self.assertContains(r, '$25280.00')  # total declarado

        r = self.client.get(url, {'periodo': 'rango',
                                  'desde': '2026-12-01', 'hasta': '2026-12-10'})
        self.assertNotContains(r, f'<td>#{t1.pk}</td>')
        self.assertContains(r, f'<td>#{t2.pk}</td>')

        r = self.client.get(url, {'periodo': 'todos'})
        self.assertContains(r, f'<td>#{t1.pk}</td>')
        self.assertContains(r, f'<td>#{t2.pk}</td>')
        # Turno abierto no debe aparecer.
        self.assertNotContains(r, '999.00')

    def test_menu_finanzas_tiene_transferencias(self):
        r = self.client.get(reverse('core:dashboard'))
        self.assertContains(r, 'Transferencias')
        self.assertIn(reverse('core:transferencias_lista'), r.content.decode())
