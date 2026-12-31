"""Regresión: conteo físico flotante en el POS + barra superior limpia.

- Botón «Conteo» en la barra del POS: abre ventana flotante (endpoint
  pos_conteo_abrir) que devuelve productos + lo ya anotado, nunca stock.
- Autoguardado por línea (conteo_autosave) y restauración del borrador.
- Barra superior: fuera sincronizar/entradas/mis ventas/monitor;
  registrar deudas en rojo; conteo presente.
"""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (Categoria, ConteoCiego, ConteoCiegoLinea, Empleado,
                     PerfilUsuario, Producto, Turno)


class PosConteoFlotanteTest(TestCase):
    def setUp(self):
        self.cajero = User.objects.create_user('pc_cajero', password='x12345')
        PerfilUsuario.objects.filter(user=self.cajero).update(rol='cajero')
        self.empleado = Empleado.objects.create(
            user=self.cajero, salario=0, activo=True)
        self.turno = Turno.objects.create(empleado=self.empleado, abierto=True)
        self.cat = Categoria.objects.create(nombre='ConteoCat')
        self.p1 = Producto.objects.create(
            nombre='ProdConteoA', unidad_medida='unidades',
            precio_compra=1, precio_venta=5, stock=D('10'),
            categoria=self.cat)
        self.p2 = Producto.objects.create(
            nombre='ProdConteoB', unidad_medida='lb',
            precio_compra=1, precio_venta=5, stock=D('8'),
            permite_decimal=True, categoria=self.cat)
        self.client.login(username='pc_cajero', password='x12345')

    def test_boton_conteo_y_barra_limpia(self):
        r = self.client.get(reverse('core:pos'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        # Botón de conteo flotante presente.
        self.assertIn('id="btnConteo"', html)
        self.assertIn('abrirConteo()', html)
        self.assertIn('id="conteoModal"', html)
        # Autoguardado y restauración del borrador.
        self.assertIn('conteoGuardarServidor', html)
        self.assertIn('conteoGuardarLocal', html)
        self.assertIn(reverse('core:pos_conteo_abrir'), html)
        # Barra superior: fuera los botones pedidos, deudas en rojo.
        self.assertNotIn('id="btnSync"', html)
        self.assertNotIn('misVentasModal" title', html)
        self.assertNotIn('misEntradasModal" title', html)
        self.assertNotIn('Monitor del cliente (TV)', html)
        self.assertIn('icon-btn-rojo" data-bs-toggle="modal" data-bs-target="#registrarDeudaModal"', html)

    def test_abrir_conteo_devuelve_productos_sin_stock(self):
        r = self.client.post(reverse('core:pos_conteo_abrir'))
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d['ok'])
        conteo = ConteoCiego.objects.get(pk=d['conteo_id'])
        self.assertEqual(conteo.estado, 'abierto')
        nombres = {p['nombre'] for p in d['productos']}
        self.assertEqual(nombres, {'ProdConteoA', 'ProdConteoB'})
        # Conteo a ciegas: NUNCA se envía el stock del sistema.
        for p in d['productos']:
            self.assertNotIn('stock', p)

    def test_reabrir_continua_el_conteo_con_lo_anotado(self):
        r1 = self.client.post(reverse('core:pos_conteo_abrir'))
        cid = r1.json()['conteo_id']
        ConteoCiegoLinea.objects.create(
            conteo=ConteoCiego.objects.get(pk=cid),
            producto=self.p1, cantidad=D('7'))
        # Volver a abrir: mismo conteo, con la línea ya anotada.
        r2 = self.client.post(reverse('core:pos_conteo_abrir'))
        d = r2.json()
        self.assertEqual(d['conteo_id'], cid)
        self.assertEqual(d['lineas'], {str(self.p1.pk): '7.000'})

    def test_sin_turno_o_sin_ficha_da_error_claro(self):
        Turno.objects.filter(pk=self.turno.pk).update(abierto=False)
        r = self.client.post(reverse('core:pos_conteo_abrir'))
        self.assertEqual(r.status_code, 400)
        self.assertIn('turno', r.json()['error'])

    def test_terminar_y_comparar_es_post_con_csrf(self):
        """El cierre desde el POS debe enviar POST (la vista es
        @require_POST): antes era un <a href> y daba HTTP 405."""
        html = self.client.get(reverse('core:pos')).content.decode()
        self.assertIn('<form method="post" id="conteoCerrarForm">', html)
        self.assertIn('name="csrfmiddlewaretoken"', html)
        self.assertIn("formCerrar.action = '/conteos/' + conteoDatos.id + '/cerrar/'", html)
        self.assertNotIn("btn.href = '/conteos/'", html)
        # Cierre real por POST: redirige a la comparación y congela el conteo.
        cid = self.client.post(reverse('core:pos_conteo_abrir')).json()['conteo_id']
        r = self.client.post(reverse('core:conteo_cerrar', args=[cid]))
        self.assertRedirects(r, reverse('core:conteo_comparar', args=[cid]),
                             fetch_redirect_response=False)
        self.assertEqual(ConteoCiego.objects.get(pk=cid).estado, 'cerrado')
        # GET sigue sin estar permitido (405), pero el POS ya no lo hace.
        self.assertEqual(
            self.client.get(reverse('core:conteo_cerrar', args=[cid])).status_code, 405)
