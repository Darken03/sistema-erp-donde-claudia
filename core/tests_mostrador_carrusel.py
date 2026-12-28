"""Carrusel de productos del mostrador tras 30 s de reposo."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Categoria, PerfilUsuario, Producto


class MostradorCarruselTest(TestCase):
    def setUp(self):
        admin = User.objects.create_user(username='adminCar', password='x12345')
        PerfilUsuario.objects.filter(user=admin).update(rol='admin')
        admin.refresh_from_db()
        admin.is_staff = True
        admin.is_superuser = True
        admin.save()
        self.client.login(username='adminCar', password='x12345')
        self.cat = Categoria.objects.create(nombre='Bebidas')
        self.p1 = Producto.objects.create(
            nombre='Botella1', codigo='C1', categoria=self.cat,
            unidad_medida='unidades', precio_compra=D('10'),
            precio_venta=D('25'), stock=D('5'), en_carrusel=True)
        self.p2 = Producto.objects.create(
            nombre='Botella2', codigo='C2', categoria=self.cat,
            unidad_medida='unidades', precio_compra=D('10'),
            precio_venta=D('30'), stock=D('3'), en_carrusel=True)
        self.p3 = Producto.objects.create(
            nombre='NoMarcado', codigo='C3', categoria=self.cat,
            unidad_medida='unidades', precio_compra=D('10'),
            precio_venta=D('40'), stock=D('9'), en_carrusel=False)
        self.p4 = Producto.objects.create(
            nombre='AgotadoMarcado', codigo='C4', categoria=self.cat,
            unidad_medida='unidades', precio_compra=D('10'),
            precio_venta=D('50'), stock=D('0'), en_carrusel=True)

    def test_api_devuelve_solo_productos_marcados_y_disponibles(self):
        r = self.client.get(reverse('core:mostrador_carrusel'))
        self.assertEqual(r.status_code, 200)
        ids = {p['id'] for p in r.json()['productos']}
        self.assertEqual(ids, {self.p1.pk, self.p2.pk})
        self.assertNotIn(self.p3.pk, ids)
        self.assertNotIn(self.p4.pk, ids)

    def test_mostrador_tiene_carrusel_y_reposo_de_30_segundos(self):
        r = self.client.get(reverse('core:mostrador_display'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertContains(r, 'id="carouselBox"')
        self.assertContains(r, 'id="carouselTrack"')
        self.assertContains(r, 'IDLE_MS = 30000')
        self.assertContains(r, 'CAR_SIZE = 4, ROTATE_MS = 8000')
        self.assertContains(r, 'baraja = mezclar(carouselData)')
        self.assertContains(r, 'carousel-mode')
        self.assertContains(r, 'id="carRain"')
        self.assertContains(r, 'data-festivo-emojis=')
        self.assertContains(r, '🎄')
        self.assertNotIn('unaVuelta + unaVuelta', html)
        self.assertIn(reverse('core:mostrador_carrusel'), html)
        self.assertContains(r, 'data-festivo="navidad"')

    def test_marcar_solo_con_stock_y_limite(self):
        # 5 productos con stock (p1,p2,p3 + 2 nuevos) y 1 agotado (p4).
        p5 = Producto.objects.create(
            nombre='Botella5', codigo='C5', categoria=self.cat,
            unidad_medida='unidades', precio_compra=D('10'),
            precio_venta=D('35'), stock=D('4'))
        p6 = Producto.objects.create(
            nombre='Botella6', codigo='C6', categoria=self.cat,
            unidad_medida='unidades', precio_compra=D('10'),
            precio_venta=D('36'), stock=D('4'))

        r = self.client.post(reverse('core:productos_carrusel_todos'),
                             {'accion': 'marcar', 'limite': '20'})
        self.assertEqual(r.status_code, 302)
        for p in (self.p1, self.p2, self.p3, p5, p6):
            p.refresh_from_db()
            self.assertTrue(p.en_carrusel)
        self.p4.refresh_from_db()
        self.assertFalse(self.p4.en_carrusel)  # sin stock NO se marca

        data = self.client.get(reverse('core:mostrador_carrusel')).json()
        ids = [x['id'] for x in data['productos']]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {self.p1.pk, self.p2.pk, self.p3.pk,
                                    p5.pk, p6.pk})
        self.assertEqual(data['total_marcados'], 5)

        r = self.client.post(reverse('core:productos_carrusel_todos'),
                             {'accion': 'desmarcar'})
        self.assertEqual(r.status_code, 302)
        self.p1.refresh_from_db()
        self.assertFalse(self.p1.en_carrusel)

    def test_mostrador_cuatro_columnas_y_autoscroll(self):
        r = self.client.get(reverse('core:mostrador_display'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'grid-template-columns:repeat(4,minmax(0,1fr))')
        self.assertContains(r, 'actualizarAutoScroll')
        # La imagen del carrusel llena todo el ancho/alto de la tarjeta (sin fondo blanco)
        self.assertContains(r, '.car-img { width:100%; aspect-ratio:4 / 5;')
        self.assertContains(r, '.car-img img { display:block; width:100%; height:100%;\n    object-fit:cover;')
        # Tarjetas estándar: alto fijo y la imagen se adapta al resto
        self.assertContains(r, 'height:clamp(480px,76vh,700px)')
        self.assertContains(r, 'body.carousel-mode .car-img { flex:1 1 0; min-height:0; aspect-ratio:auto; }')
        # Sin imagen o imagen rota: placeholder estándar, tarjeta igual de grande
        self.assertContains(r, 'normalizarSinImagen')
        # El carrito mantiene la imagen completa
        self.assertContains(r, '.avatar img { display:block; width:auto; height:auto; max-width:100%; max-height:100%;')
        # Reloj: 12 h con AM/PM y una hora más (Cuba no cambió la hora)
        self.assertContains(r, 'AJUSTE_HORAS = 1')
        self.assertContains(r, "'PM' : 'AM'")
        # Blindaje para Smart TV: lluvia acotada, polling sin colas,
        # aviso de reconexión y recarga por reposo/memoria.
        self.assertContains(r, 'carRain.childElementCount >= 22')
        self.assertContains(r, 'pollEnCurso')
        self.assertContains(r, 'mostrarReconectando')
        self.assertContains(r, 'id="reconectando"')
        self.assertContains(r, 'visibilitychange')

    def test_formulario_producto_tiene_pleca_carrusel(self):
        r = self.client.get(reverse('core:producto_editar', args=[self.p3.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Carrusel del mostrador')
        self.assertContains(r, 'name="en_carrusel"')
