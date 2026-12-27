"""Deudores VIP.

- Las NUEVAS deudas de producto se valorizan al COSTO (precio de compra x
  factor de la presentación) en vez del precio de venta.
- Las deudas previas del deudor conservan su precio original.
- Formulario de deudor con interruptor dorado «Es VIP».
- POS: tarjeta dorada para identificar al VIP y precios al costo en el
  mini-POS de deudas.
"""
import json
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (Categoria, Deudor, Deuda, Empleado, PerfilUsuario,
                     PresentacionProducto, Producto, Turno)


def _usuario(username, rol='cajero'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    u.refresh_from_db()
    return u


class DeudorVipTest(TestCase):
    def setUp(self):
        self.cajero = _usuario('vip_cajero')
        self.empleado = Empleado.objects.create(user=self.cajero, salario=0, activo=True)
        Turno.objects.create(empleado=self.empleado, abierto=True)
        self.admin = _usuario('vip_admin', 'admin')
        self.cat = Categoria.objects.create(nombre='Varios')
        self.prod = Producto.objects.create(
            nombre='Huevo VIP', codigo='SKUVIP', unidad_medida='unidades',
            precio_compra=D('1'), precio_venta=D('5'), stock=D('100'),
            categoria=self.cat)
        self.pres = PresentacionProducto.objects.create(
            producto=self.prod, nombre='Docena', factor=D('12'),
            precio=D('60'), activo=True)
        # Producto SIN presentaciones: el precio de la deuda es el de venta
        # por unidad base (y al costo para VIP).
        self.plain = Producto.objects.create(
            nombre='Refresco VIP', codigo='SKUVIPP', unidad_medida='unidades',
            precio_compra=D('2'), precio_venta=D('5'), stock=D('50'),
            categoria=self.cat)
        self.deudor = Deudor.objects.create(
            nombre='Juan', alias='Juanchi', ci='9988776')
        self.client.login(username='vip_cajero', password='x12345')

    def _deuda_producto(self, cantidad='2', presentacion_id=None, producto=None):
        item = {'producto_id': (producto or self.prod).pk, 'cantidad': cantidad}
        if presentacion_id is not None:
            item['presentacion_id'] = presentacion_id
        r = self.client.post(
            reverse('core:pos_deuda_crear'),
            data=json.dumps({'deudor_id': self.deudor.pk, 'items': [item]}),
            content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_deudor_normal_cobra_precio_venta(self):
        self._deuda_producto('2', producto=self.plain)
        d = Deuda.objects.filter(deudor=self.deudor, tipo='producto').latest('id')
        self.assertEqual(d.precio_unitario, D('5'))   # precio venta
        self.assertEqual(d.monto, D('10'))            # 2 x 5

    def test_deudor_vip_cobra_costo(self):
        self.deudor.es_vip = True
        self.deudor.save()
        self._deuda_producto('2', producto=self.plain)
        d = Deuda.objects.filter(deudor=self.deudor, tipo='producto').latest('id')
        self.assertEqual(d.precio_unitario, D('2'))   # COSTO por unidad base
        self.assertEqual(d.monto, D('4'))             # 2 x costo

    def test_deudor_vip_costo_por_factor_de_presentacion(self):
        self.deudor.es_vip = True
        self.deudor.save()
        self._deuda_producto('1', presentacion_id=self.pres.pk)
        d = Deuda.objects.filter(deudor=self.deudor, tipo='producto').latest('id')
        # 1 docena = 12 unidades base al costo de $1 => $12 (no los $60 de venta).
        self.assertEqual(d.precio_unitario, D('12'))
        self.assertEqual(d.monto, D('12'))
        self.assertEqual(d.cantidad_base, D('12'))
        # La foto del costo base sigue siendo la de compra.
        self.assertEqual(d.costo_unitario_base, D('1'))

    def test_deudas_previas_del_vip_no_cambian(self):
        # Deuda ANTES de ser VIP: precio de venta.
        self._deuda_producto('2', producto=self.plain)   # $10 (2 x $5)
        self.deudor.es_vip = True
        self.deudor.save()
        # Deuda NUEVA siendo VIP: costo.
        self._deuda_producto('3', producto=self.plain)   # $6 (3 x $2)
        deudas = Deuda.objects.filter(
            deudor=self.deudor, tipo='producto').order_by('id')
        primera, segunda = list(deudas)[:2]
        self.assertEqual(primera.monto, D('10'))      # se quedó como estaba
        self.assertEqual(primera.precio_unitario, D('5'))
        self.assertEqual(segunda.monto, D('6'))       # nueva al costo
        self.assertEqual(segunda.precio_unitario, D('2'))

    def test_formulario_guarda_y_edita_es_vip(self):
        self.client.logout()
        self.client.login(username='vip_admin', password='x12345')
        r = self.client.post(reverse('core:deudor_crear'), {
            'nombre': 'Ana', 'alias': 'Anita', 'apellido': '', 'ci': '',
            'telefono': '', 'es_vip': 'on'})
        self.assertEqual(r.status_code, 302)
        ana = Deudor.objects.get(nombre='Ana')
        self.assertTrue(ana.es_vip)

        # El formulario muestra el interruptor dorado.
        r = self.client.get(reverse('core:deudor_editar', args=[ana.pk]))
        self.assertContains(r, 'name="es_vip"')
        self.assertContains(r, 'Es VIP')
        self.assertContains(r, 'VIP ACTIVO')

        # Editar: quitar VIP.
        r = self.client.post(reverse('core:deudor_editar', args=[ana.pk]), {
            'nombre': 'Ana', 'alias': 'Anita', 'apellido': '', 'ci': '',
            'telefono': ''})
        self.assertEqual(r.status_code, 302)
        ana.refresh_from_db()
        self.assertFalse(ana.es_vip)

        # Detalle del deudor VIP muestra la insignia dorada.
        ana.es_vip = True
        ana.save()
        r = self.client.get(reverse('core:deudor_detalle', args=[ana.pk]))
        self.assertContains(r, 'VIP')

    def test_jsons_del_pos_incluyen_es_vip(self):
        self.deudor.es_vip = True
        self.deudor.save()
        r = self.client.get(reverse('core:pos_deudores'))
        self.assertTrue(r.json()['deudores'][0]['es_vip'])
        r = self.client.get(reverse('core:pos_deudor_detalle', args=[self.deudor.pk]))
        self.assertTrue(r.json()['es_vip'])

    def test_pos_tarjeta_dorada_y_precios_al_costo(self):
        r = self.client.get(reverse('core:pos'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        # Tarjeta dorada del VIP en la lista y al seleccionarlo.
        self.assertIn("deu-item'+(d.es_vip?' vip':'')", html)
        self.assertIn('deuAplicarVip', html)
        self.assertIn('deu-vip-tag', html)
        self.assertIn('deu-selected.vip', html)
        # Precios al costo para VIP en el mini-POS de deudas.
        self.assertIn('deuPrecioLinea', html)
        self.assertIn('"costo":', html)  # JSON de productos con precio_compra
        # Modal de cobro: subir/bajar cantidades con las validaciones de siempre.
        self.assertIn('cobrar-qty', html)
        self.assertIn("updateQty('+i+',-1)", html)
        self.assertIn("updateQty('+i+',1)", html)
        self.assertIn("removeFromCart('+i+')", html)
        self.assertIn('if (cobroModalVisible()) renderCobroCart();', html)
