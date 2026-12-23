"""Avisa a Passenger/CPanel de que debe recargar la app.

Tras subir código o plantillas nuevas, ejecuta en el servidor:

    python manage.py touch_restart

Passenger vigila tmp/restart.txt y también detecta cambios en el mtime del
entrypoint WSGI. Se tocan ambos para forzar el reinicio de los workers aunque
uno de los dos mecanismos esté desactivado en el hosting.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Fuerza el reinicio de Passenger (restart.txt + entrypoint WSGI).'

    def handle(self, *args, **options):
        base = Path(settings.BASE_DIR)
        ruta = base / 'tmp' / 'restart.txt'
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tocados = [ruta]
        for entry in ('passenger_wsgi.py', 'system_erp/wsgi.py'):
            p = base / entry
            if p.exists():
                p.touch()
                tocados.append(p)
        self.stdout.write(self.style.SUCCESS(
            f'Reinicio solicitado en {base}:\n  '
            + '\n  '.join(str(p) for p in tocados)))
