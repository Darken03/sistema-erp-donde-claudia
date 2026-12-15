"""Valores globales para las plantillas."""


def static_version(request):
    """Sufijo ?v= para CSS/JS/imágenes.

    Cada vez que se suban archivos estáticos nuevos hay que cambiar
    STATIC_VERSION en settings.py; así el navegador pide el archivo de nuevo
    en lugar de servir la copia vieja de su caché (y de LiteSpeed).
    """
    from django.conf import settings
    return {'STATIC_VERSION': getattr(settings, 'STATIC_VERSION', '1')}
