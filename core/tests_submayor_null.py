"""El submayor no debe fallar si el usuario del movimiento fue borrado."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import MovimientoInventario, PerfilUsuario, Producto


class SubmayorUsuarioNuloTest(TestCase):
    def test_movimiento_sin_usuario_muestra_sistema(self):
        admin = User.objects.create_user(username='adminSub', password='x')
        PerfilUsuario.objects.filter(user=admin).update(rol='admin')
        admin.refresh_from_db()
        admin.is_staff = True
        admin.is_superuser = True
        admin.save()
        producto = Producto.objects.create(
            nombre='Producto Submayor', unidad_medida='unidades',
            precio_compra=D('10'), precio_venta=D('20'), stock=D('5'))
        MovimientoInventario.objects.create(
            producto=producto, tipo='ajuste', cantidad=D('1'),
            stock_anterior=D('4'), stock_nuevo=D('5'),
            descripcion='Ajuste sin usuario', usuario=None)

        self.client.login(username='adminSub', password='x')
        r = self.client.get(reverse('core:submayor_detalle', args=[producto.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Sistema')
