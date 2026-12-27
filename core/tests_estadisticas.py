"""Estadísticas: panel con gráficas + registro de visitas públicas.

- /estadisticas/ solo admins: ventas por día/hora/método/cajero, top
  productos vendidos y consultados en la vitrina, resumen del negocio.
- Las páginas públicas cuentan visitas (visitantes únicos por hash de
  IP+agente, sin guardar la IP) y el detalle del producto del modal
  registra 'producto:<id>' para el ranking de consultados.
- Los bots (WhatsApp, Facebook, rastreadores) y clientes sin User-Agent
  no cuentan.
"""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (Categoria, DetalleVenta, Deudor, PerfilUsuario,
                     Producto, Venta, VisitaTienda)

# El cliente de pruebas no envía User-Agent: usar uno de navegador real.
UA = 'Mozilla/5.0 (Linux; Android 13) DondeClauTest/1.0'


def _usuario(username, rol='admin'):
    u = User.objects.create_user(username=username, password='x12345')
    PerfilUsuario.objects.filter(user=u).update(rol=rol)
    return u


class EstadisticasTest(TestCase):
    def setUp(self):
        self.admin = _usuario('est_admin')
        self.cajero = _usuario('est_cajero', 'cajero')
        self.cat = Categoria.objects.create(nombre='EstCat')
        self.prod = Producto.objects.create(
            nombre='EstColaX', unidad_medida='unidades',
            precio_compra=1, precio_venta=5, stock=D('9'),
            categoria=self.cat)

    def _vender(self, total=D('100'), metodo='efectivo', cajero=None):
        v = Venta.objects.create(
            numero_venta=Venta.generar_numero(), total=total,
            metodo_pago=metodo,
            cajero=cajero, cajero_nombre=(cajero.username if cajero else ''))
        DetalleVenta.objects.create(
            venta=v, producto=self.prod, cantidad=D('2'),
            precio_unitario=D('5'))
        return v

    def test_panel_protegido_y_con_datos(self):
        url = reverse('core:estadisticas')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username='est_cajero', password='x12345')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username='est_admin', password='x12345')

        self._vender(D('100'), 'efectivo', self.cajero)
        self._vender(D('200'), 'transferencia')
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        # Gráficas presentes.
        for canvas in ('chVentasDia', 'chVisitas', 'chMetodos', 'chHoras',
                       'chTopProductos', 'chConsultados', 'chCajeros'):
            self.assertIn(canvas, html)
        # El JSON lleva el top de productos y los métodos con ventas.
        self.assertIn('EstColaX', html)
        self.assertIn('"Efectivo"', html)
        self.assertIn('"Transferencia"', html)
        self.assertIn('resumen', html)

    def test_paginas_publicas_cuentan_visitas(self):
        VisitaTienda.objects.all().delete()
        self.client.get(reverse('core:store'), HTTP_USER_AGENT=UA)
        self.client.get(reverse('core:store_buscar'), HTTP_USER_AGENT=UA)
        self.client.get(reverse('core:store_categoria', args=[self.cat.pk]),
                        HTTP_USER_AGENT=UA)
        paginas = set(VisitaTienda.objects.values_list('pagina', flat=True))
        self.assertEqual(paginas, {'tienda', 'buscador', 'categoria'})

    def test_modal_de_producto_registra_consulta(self):
        VisitaTienda.objects.all().delete()
        self.client.get(reverse('core:store_producto_api', args=[self.prod.pk]),
                        HTTP_USER_AGENT=UA)
        self.assertTrue(VisitaTienda.objects.filter(
            pagina='producto:%d' % self.prod.pk).exists())

    def test_los_bots_no_cuentan(self):
        VisitaTienda.objects.all().delete()
        self.client.get(reverse('core:store'),
                        HTTP_USER_AGENT='WhatsApp/2.19.81')
        self.client.get(reverse('core:store'),
                        HTTP_USER_AGENT='facebookexternalhit/1.1')
        self.client.get(reverse('core:store'), HTTP_USER_AGENT='')
        self.assertEqual(VisitaTienda.objects.count(), 0)

    def test_visitantes_unicos_por_dia(self):
        # Dos vistas del mismo visitante = 1 visitante, 2 páginas vistas.
        VisitaTienda.objects.all().delete()
        self.client.get(reverse('core:store'), HTTP_USER_AGENT=UA, REMOTE_ADDR='10.0.0.1')
        self.client.get(reverse('core:store_buscar'), HTTP_USER_AGENT=UA, REMOTE_ADDR='10.0.0.1')
        self.client.get(reverse('core:store'), HTTP_USER_AGENT=UA, REMOTE_ADDR='10.0.0.7')
        self.assertEqual(VisitaTienda.objects.count(), 3)
        self.assertEqual(VisitaTienda.objects.values('clave').distinct().count(), 2)

    def test_boton_en_dashboard(self):
        self.client.login(username='est_admin', password='x12345')
        r = self.client.get(reverse('core:dashboard'))
        self.assertContains(r, reverse('core:estadisticas'))
        self.assertContains(r, 'Estadísticas')
