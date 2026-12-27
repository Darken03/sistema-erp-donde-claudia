"""Marca (o desmarca) «Carrusel del mostrador» en todos los productos activos.

En el servidor:

    python manage.py marcar_carrusel_todos              # marcar todos
    python manage.py marcar_carrusel_todos --desmarcar  # quitar a todos
"""
from django.core.management.base import BaseCommand

from core.models import Producto


class Command(BaseCommand):
    help = 'Marca todos los productos activos para el carrusel del mostrador.'

    def add_arguments(self, parser):
        parser.add_argument('--desmarcar', action='store_true',
                            help='Desmarca el carrusel en todos los productos.')

    def handle(self, *args, **opts):
        valor = not opts['desmarcar']
        total = Producto.objects.filter(activo=True).update(en_carrusel=valor)
        disponibles = Producto.objects.filter(
            activo=True, en_carrusel=True, visible_pos=True, stock__gt=0
        ).count()
        self.stdout.write(self.style.SUCCESS(
            f'{total} producto(s) {"marcados" if valor else "desmarcados"} '
            f'para el carrusel. Disponibles ahora para mostrar: {disponibles}.'))
