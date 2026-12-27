"""Marca productos con existencia para el carrusel del mostrador.

En el servidor:

    python manage.py marcar_carrusel_todos              # todos los que tienen stock
    python manage.py marcar_carrusel_todos --limite 20  # solo 20 con stock > 0
    python manage.py marcar_carrusel_todos --desmarcar

Solo se marcan productos activos, visibles en POS y con stock > 0.
"""
from django.core.management.base import BaseCommand

from core.models import Producto


class Command(BaseCommand):
    help = 'Marca productos CON STOCK para el carrusel del mostrador.'

    def add_arguments(self, parser):
        parser.add_argument('--limite', type=int, default=None,
                            help='Cantidad máxima de productos a marcar (ej. 20).')
        parser.add_argument('--desmarcar', action='store_true',
                            help='Desmarca el carrusel en todos los productos.')

    def handle(self, *args, **opts):
        if opts['desmarcar']:
            total = Producto.objects.filter(activo=True).update(en_carrusel=False)
            self.stdout.write(self.style.SUCCESS(
                f'{total} producto(s) desmarcados del carrusel.'))
            return

        disponibles = list(Producto.objects.filter(
            activo=True, visible_pos=True, stock__gt=0).order_by('?'))
        limite = opts['limite']
        if limite is not None and limite > 0:
            elegidos = disponibles[:limite]
            # Se reemplaza la selección anterior para no acumular productos
            # sin stock ni exceder el límite pedido.
            Producto.objects.filter(activo=True).update(en_carrusel=False)
            ids = [p.pk for p in elegidos]
            Producto.objects.filter(pk__in=ids).update(en_carrusel=True)
            marcados = len(ids)
        else:
            Producto.objects.filter(activo=True).update(en_carrusel=False)
            ids = [p.pk for p in disponibles]
            Producto.objects.filter(pk__in=ids).update(en_carrusel=True)
            marcados = len(ids)

        self.stdout.write(self.style.SUCCESS(
            f'{marcados} producto(s) con stock > 0 marcados para el carrusel '
            f'(de {len(disponibles)} disponibles).'))
