"""Valores globales para las plantillas."""
from django.conf import settings
from django.utils import timezone


def tema_navidad(request):
    """Activa el tema navideño del POS solo durante el periodo configurable.

    Los estilos normales nunca se modifican: el CSS/JS navideño se carga
    además, scoperado a `.pos-shell`. A partir de TEMA_NAVIDAD_HASTA
    (04/01/2027) deja de cargarse automáticamente.
    """
    hoy = timezone.localdate()
    desde = getattr(settings, 'TEMA_NAVIDAD_DESDE', None)
    hasta = getattr(settings, 'TEMA_NAVIDAD_HASTA', None)
    activo = True
    if desde is not None and hoy < desde:
        activo = False
    if hasta is not None and hoy >= hasta:
        activo = False
    return {'es_navidad': activo}



def static_version(request):
    """Sufijo ?v= para CSS/JS/imágenes.

    Cada vez que se suban archivos estáticos nuevos hay que cambiar
    STATIC_VERSION en settings.py; así el navegador pide el archivo de nuevo
    en lugar de servir la copia vieja de su caché (y de LiteSpeed).
    """
    from django.conf import settings
    return {'STATIC_VERSION': getattr(settings, 'STATIC_VERSION', '1')}
