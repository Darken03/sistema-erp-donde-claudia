from decimal import Decimal
from django.test import TestCase
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from .models import (
    Empleado, PerfilUsuario, Producto, Turno, Venta, Gasto,
    ArqueoTurno, ConteoCiego, ConteoCiegoLinea,
)


def _usuario(username, rol='cajero'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    # Sin esto, la caché de u.perfil (rol viejo) revierte el update al guardar u.
    u.refresh_from_db()
    return u


class ArqueoConteoTest(TestCase):
    def setUp(self):
        self.cajero = _usuario('cajero1')
        self.admin = _usuario('admin1', 'admin')
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.empleado = Empleado.objects.create(user=self.cajero, salario=0, activo=True)
        self.turno = Turno.objects.create(empleado=self.empleado)
        self.prod = Producto.objects.create(
            nombre='Cafe', unidad_medida='unidades', precio_compra=10,
            precio_venta=20, stock=Decimal('100'), permite_decimal=False)
        # Venta del turno: 2 x $20 en efectivo, paga $50 → vuelto $10.
        self.venta = Venta.objects.create(
            numero_venta='VTA-000001', cajero=self.cajero, turno=self.turno,
            subtotal=40, total=40, metodo_pago='efectivo',
            monto_recibido=50, monto_transferencia=0, cambio=10)
        Gasto.objects.create(
            numero_gasto='GST-000001', cajero=self.cajero, turno=self.turno,
            cantidad_efectivo=5, cantidad_transferencia=0, categoria='caja')

    def test_mi_panel_cajero_ok_y_admin_rebota(self):
        self.client.login(username='cajero1', password='x12345')
        r = self.client.get(reverse('core:mi_panel'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Arqueo de turno')
        self.client.login(username='admin1', password='x12345')
        r = self.client.get(reverse('core:mi_panel'))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.url.endswith('/dashboard/'))

    def test_arqueo_paso1_y_paso2_cuadrado(self):
        self.client.login(username='cajero1', password='x12345')
        # Paso 1: fondo 100. Esperado ef = (50-10) - 5 + 100 = 135.
        r = self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '100'})
        self.assertEqual(r.status_code, 302)
        arq = ArqueoTurno.objects.get(turno=self.turno)
        self.assertTrue(arq.paso1_listo)
        self.assertEqual(arq.esperado_efectivo, Decimal('135'))
        # Paso 2: declara 1x$100 + 1x$20 + 3x$5 = 135, tr 0 → cuadra sin motivo.
        r = self.client.post('/arqueo/', {
            'action': 'declarar', 'denom_100': '1', 'denom_20': '1',
            'denom_5M': '3', 'contado_transferencia': '0', 'observacion': '',
        })
        self.assertEqual(r.status_code, 302)
        arq.refresh_from_db()
        self.assertEqual(arq.estado, 'declarado')
        self.assertEqual(arq.contado_efectivo, Decimal('135'))
        self.assertEqual(arq.diferencia_total, Decimal('0'))

    def test_arqueo_ciego_no_revela_esperado_y_declara_sin_motivo(self):
        """Conteo ciego del arqueo: la página NO muestra el esperado del
        sistema ni faltante/sobrante, y se puede declarar un descuadre
        sin motivo (la diferencia solo la ve el admin al confirmar)."""
        self.client.login(username='cajero1', password='x12345')
        self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '0'})
        # Paso 2 no revela esperado ni diferencia.
        r = self.client.get('/arqueo/?paso=2')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'esperado')
        self.assertNotContains(r, 'Esperado')
        self.assertNotContains(r, 'Diferencia')
        # Declara 30 vs esperado 35 → faltan 5, pero SIN motivo declara igual.
        r = self.client.post('/arqueo/', {
            'action': 'declarar', 'denom_20': '1', 'denom_10': '1',
            'contado_transferencia': '0', 'observacion': '',
        })
        self.assertEqual(r.status_code, 302)
        arq = ArqueoTurno.objects.get(turno=self.turno)
        self.assertEqual(arq.estado, 'declarado')
        self.assertEqual(arq.contado_efectivo, Decimal('30'))
        self.assertEqual(arq.diferencia_total, Decimal('-5'))
        # Pantalla de espera: muestra lo declarado, pero no el esperado.
        r = self.client.get('/arqueo/?paso=2')
        self.assertNotContains(r, 'esperado')
        self.assertNotContains(r, 'Esperado')

    def test_confirmar_cierra_turno(self):
        self.client.login(username='cajero1', password='x12345')
        self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '0'})
        self.client.post('/arqueo/', {
            'action': 'declarar', 'denom_20': '1', 'denom_10': '1',
            'denom_5M': '1', 'contado_transferencia': '0', 'observacion': '',
        })
        self._conteo_cerrado_decidido()
        self.client.login(username='admin1', password='x12345')
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]),
                             {'decision': 'aceptar', 'decision_nota': ''})
        self.assertEqual(r.status_code, 302)
        self.turno.refresh_from_db()
        self.assertFalse(self.turno.abierto)
        self.assertEqual(self.turno.arqueo.estado, 'confirmado')
        self.assertEqual(self.turno.arqueo.decision, 'aceptar')

    def _conteo_cerrado_decidido(self, cantidad='98', decision='ajustado'):
        conteo = ConteoCiego.objects.create(
            turno=self.turno, creado_por=self.cajero, estado='cerrado',
            fecha_cierre=timezone.now(), decision=decision,
            decidido_por=self.admin)
        ConteoCiegoLinea.objects.create(
            conteo=conteo, producto=self.prod, cantidad=Decimal(cantidad),
            stock_sistema=self.prod.stock)
        return conteo

    def test_confirmar_exige_decision(self):
        self.client.login(username='cajero1', password='x12345')
        self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '0'})
        self.client.post('/arqueo/', {
            'action': 'declarar', 'denom_20': '1', 'denom_10': '1',
            'denom_5M': '1', 'contado_transferencia': '0', 'observacion': '',
        })
        self.client.login(username='admin1', password='x12345')
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]), {})
        self.assertEqual(r.status_code, 302)
        self.turno.refresh_from_db()
        self.assertTrue(self.turno.abierto)

    def test_faltante_como_gasto(self):
        self.client.login(username='cajero1', password='x12345')
        self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '0'})
        # Esperado 35, declara 30 → faltan 5.
        self.client.post('/arqueo/', {
            'action': 'declarar', 'denom_20': '1', 'denom_10': '1',
            'contado_transferencia': '0', 'observacion': 'Faltan $5',
        })
        arq = ArqueoTurno.objects.get(turno=self.turno)
        arq.estado = 'declarado'
        arq.declarado_por = self.cajero
        arq.save(update_fields=['estado', 'declarado_por'])
        self._conteo_cerrado_decidido()
        self.client.login(username='admin1', password='x12345')
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]),
                             {'decision': 'gasto', 'decision_nota': 'Se registra'})
        self.assertEqual(r.status_code, 302)
        from .models import Gasto as _G
        g = _G.objects.filter(turno=self.turno, categoria='caja').first()
        self.assertIsNotNone(g)
        self.assertEqual(g.cantidad_efectivo, Decimal('5'))
        self.turno.refresh_from_db()
        self.assertFalse(self.turno.abierto)

    def test_gasto_rechazado_si_hay_sobrante(self):
        self.client.login(username='cajero1', password='x12345')
        self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '0'})
        # Esperado 35, declara 40 → sobran 5.
        self.client.post('/arqueo/', {
            'action': 'declarar', 'denom_20': '2',
            'contado_transferencia': '0', 'observacion': 'Sobra',
        })
        arq = ArqueoTurno.objects.get(turno=self.turno)
        arq.estado = 'declarado'
        arq.declarado_por = self.cajero
        arq.save(update_fields=['estado', 'declarado_por'])
        self.client.login(username='admin1', password='x12345')
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]),
                             {'decision': 'gasto', 'decision_nota': ''})
        self.assertEqual(r.status_code, 302)
        self.turno.refresh_from_db()
        self.assertTrue(self.turno.abierto)

    def test_admin_revisa_turno_y_conteo(self):
        self.client.login(username='cajero1', password='x12345')
        self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '0'})
        self.client.post(reverse('core:conteo_lista'))
        conteo = ConteoCiego.objects.get(turno=self.turno)
        self.client.post(reverse('core:conteo_contar', args=[conteo.pk]),
                         {'cant_%d' % self.prod.pk: '98'})
        self.client.post(reverse('core:conteo_cerrar', args=[conteo.pk]))
        self.client.login(username='admin1', password='x12345')
        r = self.client.get(reverse('core:arqueos_admin'))
        self.assertEqual(r.status_code, 200)
        r = self.client.get(reverse('core:revisar_turno', args=[self.turno.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Conteo #')
        # Ajustar: el sistema pasa de 100 a 98 + movimiento de ajuste.
        r = self.client.post(reverse('core:conteo_decidir', args=[conteo.pk]),
                             {'accion': 'ajustar', 'decision_nota': 'ok'})
        self.assertEqual(r.status_code, 302)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, Decimal('98'))
        from .models import MovimientoInventario as _M
        self.assertTrue(_M.objects.filter(
            producto=self.prod, tipo='ajuste',
            descripcion__contains='conteo ciego').exists())
        conteo.refresh_from_db()
        self.assertEqual(conteo.decision, 'ajustado')
        # La ficha de hoy queda anclada al final contado (98), no al revés.
        from .models import InventarioDiario as _ID
        from datetime import date as _date
        inv = _ID.objects.filter(fecha=_date.today(), producto=self.prod).first()
        if inv is not None:
            self.assertEqual(inv.stock_final, Decimal('98'))

    def test_reconteo_reabre_a_ciegas(self):
        self.client.login(username='cajero1', password='x12345')
        self.client.post(reverse('core:conteo_lista'))
        conteo = ConteoCiego.objects.get(turno=self.turno)
        self.client.post(reverse('core:conteo_contar', args=[conteo.pk]),
                         {'cant_%d' % self.prod.pk: '50'})
        self.client.post(reverse('core:conteo_cerrar', args=[conteo.pk]))
        self.client.login(username='admin1', password='x12345')
        r = self.client.post(reverse('core:conteo_decidir', args=[conteo.pk]),
                             {'accion': 'recontar', 'decision_nota': 'dudoso'})
        self.assertEqual(r.status_code, 302)
        conteo.refresh_from_db()
        self.assertEqual(conteo.estado, 'abierto')
        self.assertIsNone(conteo.lineas.first().stock_sistema)

    def test_cajero_no_entra_a_revision_admin(self):
        self.client.login(username='cajero1', password='x12345')
        r = self.client.get(reverse('core:arqueos_admin'))
        self.assertEqual(r.status_code, 302)

    def test_eliminar_empleado_con_ventas_guarda_nombre_y_borra_fk(self):
        # cajero1 tiene venta, gasto y turno: debe borrarse de verdad y
        # esos registros conservar su nombre con la FK en NULL.
        emp_id = self.empleado.pk
        user_id = self.cajero.pk
        self.client.login(username='admin1', password='x12345')
        r = self.client.get(reverse('core:empleado_eliminar', args=[emp_id]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'conservar')
        r = self.client.post(reverse('core:empleado_eliminar', args=[emp_id]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Empleado.objects.filter(pk=emp_id).exists())
        self.assertFalse(User.objects.filter(pk=user_id).exists())

        venta = Venta.objects.get(pk=self.venta.pk)
        self.assertIsNone(venta.cajero_id)
        self.assertEqual(venta.cajero_nombre, 'cajero1')
        self.assertEqual(venta.cajero_display, 'cajero1')

        gasto = Gasto.objects.get(numero_gasto='GST-000001')
        self.assertIsNone(gasto.cajero_id)
        self.assertEqual(gasto.cajero_nombre, 'cajero1')

        turno = Turno.objects.get(pk=self.turno.pk)
        self.assertIsNone(turno.empleado_id)
        self.assertFalse(turno.abierto)
        self.assertEqual(turno.empleado_nombre, 'cajero1')
        self.assertEqual(turno.empleado_display, 'cajero1')
        self.assertEqual(turno.ventas.count(), 1)

        # Y ya no puede loguearse.
        self.client.logout()
        self.assertFalse(self.client.login(username='cajero1', password='x12345'))

    def test_eliminar_empleado_sin_movimientos_lo_borra(self):
        otro = User.objects.create_user(username='temporal', password='x12345')
        PerfilUsuario.objects.filter(user=otro).update(rol='cajero')
        emp = Empleado.objects.create(user=otro, salario=0, activo=True)
        self.client.login(username='admin1', password='x12345')
        r = self.client.post(reverse('core:empleado_eliminar', args=[emp.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(User.objects.filter(pk=otro.pk).exists())
        self.assertFalse(Empleado.objects.filter(pk=emp.pk).exists())

    def _declarar_cuadrado(self):
        self.client.login(username='cajero1', password='x12345')
        self.client.post('/arqueo/', {'action': 'fondo', 'fondo_inicial': '0'})
        self.client.post('/arqueo/', {
            'action': 'declarar', 'denom_20': '1', 'denom_10': '1',
            'denom_5M': '1', 'contado_transferencia': '0', 'observacion': '',
        })
        self.client.login(username='admin1', password='x12345')

    def test_no_cierra_sin_conteo_fisico(self):
        self._declarar_cuadrado()
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]),
                             {'decision': 'aceptar', 'decision_nota': ''})
        self.assertEqual(r.status_code, 302)
        self.turno.refresh_from_db()
        self.assertTrue(self.turno.abierto)
        # Vía rápida tampoco.
        r = self.client.post(reverse('core:turno_cerrar', args=[self.empleado.pk]))
        self.turno.refresh_from_db()
        self.assertTrue(self.turno.abierto)

    def test_no_cierra_con_conteo_abierto_ni_sin_decidir(self):
        self._declarar_cuadrado()
        conteo = ConteoCiego.objects.create(turno=self.turno, creado_por=self.cajero)
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]),
                             {'decision': 'aceptar', 'decision_nota': ''})
        self.turno.refresh_from_db()
        self.assertTrue(self.turno.abierto)
        # Cerrado pero sin decisión del admin: sigue bloqueado.
        conteo.estado = 'cerrado'
        conteo.fecha_cierre = timezone.now()
        conteo.save()
        ConteoCiegoLinea.objects.create(
            conteo=conteo, producto=self.prod, cantidad=Decimal('100'),
            stock_sistema=self.prod.stock)
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]),
                             {'decision': 'aceptar', 'decision_nota': ''})
        self.turno.refresh_from_db()
        self.assertTrue(self.turno.abierto)
        # Decidido (aceptado): ahora sí cierra.
        conteo.decision = 'aceptado'
        conteo.decidido_por = self.admin
        conteo.save()
        r = self.client.post(reverse('core:arqueo_confirmar', args=[self.turno.pk]),
                             {'decision': 'aceptar', 'decision_nota': ''})
        self.turno.refresh_from_db()
        self.assertFalse(self.turno.abierto)

    def test_no_cierra_sin_arqueo(self):
        self.client.login(username='admin1', password='x12345')
        r = self.client.post(reverse('core:turno_cerrar', args=[self.empleado.pk]))
        self.assertEqual(r.status_code, 302)
        self.turno.refresh_from_db()
        self.assertTrue(self.turno.abierto)

    def test_conteo_ciego_flujo(self):
        self.client.login(username='cajero1', password='x12345')
        # La pantalla de contar NO muestra el stock.
        r = self.client.post(reverse('core:conteo_lista'))
        conteo = ConteoCiego.objects.get(turno=self.turno)
        r = self.client.get(reverse('core:conteo_contar', args=[conteo.pk]))
        self.assertEqual(r.status_code, 200)
        # A ciegas: sin stock ni cantidades del sistema (solo código/nombre/unidad).
        self.assertNotContains(r, 'Stock')
        self.assertNotContains(r, 'value="100"')
        # Anota 98 (sistema tiene 100).
        r = self.client.post(
            reverse('core:conteo_contar', args=[conteo.pk]),
            {'cant_%d' % self.prod.pk: '98'})
        self.assertEqual(r.status_code, 302)
        # Comparar antes de cerrar lo devuelve a contar.
        r = self.client.get(reverse('core:conteo_comparar', args=[conteo.pk]))
        self.assertEqual(r.status_code, 302)
        # Cierra: congela sistema=100 y compara dif=-2.
        r = self.client.post(reverse('core:conteo_cerrar', args=[conteo.pk]))
        self.assertEqual(r.status_code, 302)
        r = self.client.get(reverse('core:conteo_comparar', args=[conteo.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '-2')


class TurnoForzarCierreTest(TestCase):
    """Cierre forzado y borrado de turnos abandonados."""

    def setUp(self):
        self.cajero = _usuario('cajeroF')
        self.admin = _usuario('adminF', 'admin')
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.empleado = Empleado.objects.create(
            user=self.cajero, salario=0, activo=True)
        self.turno = Turno.objects.create(empleado=self.empleado)
        self.client.login(username='adminF', password='x12345')

    def test_boton_forzar_cierre_en_revision(self):
        r = self.client.get(reverse('core:revisar_turno', args=[self.turno.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Forzar cierre')

    def test_forzar_cierre_sin_arqueo_ni_conteo(self):
        r = self.client.post(
            reverse('core:turno_forzar_cierre', args=[self.turno.pk]))
        self.assertEqual(r.status_code, 302)
        self.turno.refresh_from_db()
        self.assertFalse(self.turno.abierto)
        self.assertIsNotNone(self.turno.fecha_cierre)

    def test_forzar_cierre_deja_arqueo_y_conteos_coherentes(self):
        arqueo = ArqueoTurno.objects.create(
            turno=self.turno, estado='declarado', declarado_por=self.cajero)
        conteo = ConteoCiego.objects.create(
            turno=self.turno, creado_por=self.cajero)
        self.client.post(
            reverse('core:turno_forzar_cierre', args=[self.turno.pk]))
        arqueo.refresh_from_db()
        conteo.refresh_from_db()
        self.assertEqual(arqueo.estado, 'confirmado')
        self.assertEqual(arqueo.decision, 'aceptar')
        self.assertEqual(conteo.estado, 'cerrado')
        self.assertEqual(conteo.decision, 'aceptado')

    def test_no_borrar_turno_abierto_y_borrar_cerrado(self):
        # Abierto: no se borra.
        self.client.post(
            reverse('core:turno_eliminar', args=[self.turno.pk]))
        self.assertTrue(Turno.objects.filter(pk=self.turno.pk).exists())

        venta = Venta.objects.create(
            numero_venta='VTA-F001', cajero=self.cajero, turno=self.turno,
            subtotal=10, total=10, metodo_pago='efectivo',
            monto_recibido=10, cambio=0)
        self.client.post(
            reverse('core:turno_forzar_cierre', args=[self.turno.pk]))
        self.client.post(
            reverse('core:turno_eliminar', args=[self.turno.pk]))
        self.assertFalse(Turno.objects.filter(pk=self.turno.pk).exists())
        venta.refresh_from_db()
        self.assertIsNone(venta.turno_id)
        self.assertEqual(venta.total, 10)
