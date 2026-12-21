"""El esperado del arqueo debe seguir a los cambios de las ventas."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .arqueos import diferencias_arqueo, valores_esperado
from .models import ArqueoTurno, Empleado, PerfilUsuario, Turno, Venta


class ArqueoSincronizacionTest(TestCase):
    def setUp(self):
        self.cajero = User.objects.create_user(username='cajeroSync', password='x')
        PerfilUsuario.objects.filter(user=self.cajero).update(rol='cajero')
        self.admin = User.objects.create_user(username='adminSync', password='x')
        PerfilUsuario.objects.filter(user=self.admin).update(rol='admin')
        self.admin.refresh_from_db()
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.empleado = Empleado.objects.create(
            user=self.cajero, salario=0, activo=True)
        self.turno = Turno.objects.create(empleado=self.empleado)
        self.venta = Venta.objects.create(
            numero_venta='VTA-SYNC-1', cajero=self.cajero, turno=self.turno,
            subtotal=D('10000'), total=D('10000'), metodo_pago='efectivo',
            monto_recibido=D('10000'), monto_transferencia=D('0'), cambio=D('0'))
        self.arqueo = ArqueoTurno.objects.create(
            turno=self.turno, estado='declarado', fondo_inicial=D('0'))
        for campo, valor in valores_esperado(self.turno).items():
            setattr(self.arqueo, campo, valor)
        self.arqueo.save()

    def test_cambio_de_metodo_actualiza_el_esperado(self):
        # Caso 20/12: efectivo -> transferencia después de declarar.
        self.assertEqual(self.arqueo.esperado_transferencia, D('0'))
        self.venta.metodo_pago = 'transferencia'
        self.venta.monto_recibido = D('0')
        self.venta.monto_transferencia = D('10000')
        self.venta.save()

        self.arqueo.refresh_from_db()
        self.assertEqual(self.arqueo.esperado_transferencia, D('10000'))
        self.assertEqual(self.arqueo.esperado_efectivo, D('0'))
        self.assertFalse(any(diferencias_arqueo(self.turno).values()))

    def test_venta_nueva_despues_de_declarar_actualiza_esperado(self):
        Venta.objects.create(
            numero_venta='VTA-SYNC-2', cajero=self.cajero, turno=self.turno,
            subtotal=D('5000'), total=D('5000'), metodo_pago='transferencia',
            monto_recibido=D('0'), monto_transferencia=D('5000'), cambio=D('0'))
        self.arqueo.refresh_from_db()
        self.assertEqual(self.arqueo.esperado_transferencia, D('5000'))

    def test_arqueo_confirmado_se_marca_desincronizado(self):
        self.arqueo.estado = 'confirmado'
        self.arqueo.save()
        self.venta.metodo_pago = 'transferencia'
        self.venta.monto_recibido = D('0')
        self.venta.monto_transferencia = D('10000')
        self.venta.save()
        self.arqueo.refresh_from_db()
        self.assertTrue(self.arqueo.desincronizado)
        # El esperado histórico no se reescribe.
        self.assertEqual(self.arqueo.esperado_transferencia, D('0'))

    def test_revision_muestra_aviso_y_confirmar_lo_bloquea(self):
        # Dejar el esperado viejo a propósito (simula un turno histórico).
        self.arqueo.esperado_transferencia = D('9840')
        self.arqueo.save()
        self.venta.metodo_pago = 'transferencia'
        self.venta.monto_transferencia = D('18880')
        self.venta.monto_recibido = D('0')
        #Evitar que el signal lo corrija: se guarda con update (sin signals).
        Venta.objects.filter(pk=self.venta.pk).update(
            metodo_pago='transferencia', monto_transferencia=D('18880'),
            monto_recibido=D('0'))

        self.client.login(username='adminSync', password='x')
        r = self.client.get(reverse('core:revisar_turno', args=[self.turno.pk]))
        self.assertContains(r, 'Esperado desactualizado')
        r = self.client.post(
            reverse('core:arqueo_confirmar', args=[self.turno.pk]),
            {'decision': 'aceptar'})
        self.assertEqual(r.status_code, 302)
        self.arqueo.refresh_from_db()
        self.assertEqual(self.arqueo.estado, 'declarado')

        # El admin sincroniza explícitamente y ya puede confirmar.
        r = self.client.post(
            reverse('core:arqueo_sincronizar', args=[self.turno.pk]))
        self.assertEqual(r.status_code, 302)
        self.arqueo.refresh_from_db()
        self.assertEqual(self.arqueo.esperado_transferencia, D('18880'))
