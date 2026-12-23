"""Valores globales para las plantillas."""
from django.conf import settings

from .temas import tema_actual


def tema_festivo(request):
    """Tema visual vigente por fecha para store, POS y administración.

    Fuera de los rangos del calendario devuelve el tema normal, sin decora-
    ciones festivas. `es_navidad` se mantiene por compatibilidad con vistas
    y tests anteriores.
    """
    tema = tema_actual()
    return {
        'tema': tema,
        'es_navidad': tema['clave'] == 'navidad',
    }


# Alias conservado para compatibilidad.
tema_navidad = tema_festivo


def static_version(request):
    """Sufijo ?v= para CSS/JS/imágenes (cache-buster en CPanel)."""
    return {'STATIC_VERSION': getattr(settings, 'STATIC_VERSION', '1')}
