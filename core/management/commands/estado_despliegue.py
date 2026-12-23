"""Diagnóstico rápido del estado del despliegue y del tema vigente.

En el servidor:

    python manage.py estado_despliegue

Muestra la ruta de la app, versión de estáticos, tema activo por fecha y
si las plantillas ya incluyen los cambios esperados.
"""
import subprocess

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.temas import tema_actual


class Command(BaseCommand):
    help = 'Muestra versión, tema vigente y estado de plantillas.'

    def handle(self, *args, **opts):
        base = settings.BASE_DIR
        self.stdout.write(f'BASE_DIR: {base}')
        self.stdout.write(f'Fecha local: {timezone.localdate()} '
                          f'({timezone.get_current_timezone_name()})')
        t = tema_actual()
        self.stdout.write(
            f"Tema vigente: clave='{t['clave']}' nombre='{t['nombre']}' "
            f"activo={t['activo']} hasta={t['fin']}")
        self.stdout.write(f'STATIC_VERSION: {settings.STATIC_VERSION}')
        try:
            rev = subprocess.check_output(
                ['git', 'log', '-1', '--oneline'], cwd=base,
                stderr=subprocess.DEVNULL).decode().strip()
            self.stdout.write(f'Commit: {rev}')
        except Exception:
            self.stdout.write('Commit: (no disponible)')
        for rel in ('templates/base.html', 'templates/core/store.html',
                    'static/css/festivos.css'):
            p = base / rel
            if not p.exists():
                self.stdout.write(f'  {rel}: NO EXISTE')
                continue
            txt = p.read_text(encoding='utf-8', errors='ignore')
            self.stdout.write(
                f'  {rel}: festivo-bar={txt.count("festivo-bar")} '
                f'festivo-garland={txt.count("festivo-garland")} '
                f'data-festivo={txt.count("data-festivo")}')
