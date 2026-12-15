"""Avisa a Passenger/CPanel de que debe recargar la app.

Tras subir código o plantillas nuevas, ejecuta en el servidor:

    python manage.py touch_restart

Passenger vigila tmp/restart.txt: al cambiar su fecha de modificación
reinicia los workers, que dejan de servir el código Python en memoria.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Actualiza tmp/restart.txt para que Passenger recargue la app.'

    def handle(self, *args, **options):
        ruta = Path(settings.BASE_DIR) / 'tmp' / 'restart.txt'
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.touch()
        self.stdout.write(self.style.SUCCESS(f'Passenger reiniciado: {ruta}'))
