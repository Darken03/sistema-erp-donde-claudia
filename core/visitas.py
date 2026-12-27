"""Registro de visitas a las páginas públicas de la tienda.

Cada vista de página pública cuenta una fila en ``VisitaTienda``. La
``clave`` es un hash de IP + agente de usuario: permite contar
visitantes únicos por día sin guardar datos personales.

Nunca rompe la página pública: cualquier fallo se ignora.
"""
import hashlib

from django.utils import timezone

from .models import VisitaTienda

# Agentes que no son personas: no cuentan como visitas.
_BOTS = ('bot', 'crawl', 'spider', 'facebookexternalhit', 'whatsapp',
         'preview', 'slurp', 'headless', 'curl', 'wget', 'python-requests')


def registrar_visita(request, pagina):
    """Cuenta una vista de página pública. Silenciosa ante todo error."""
    try:
        ua = (request.META.get('HTTP_USER_AGENT') or '').lower()
        if not ua or any(b in ua for b in _BOTS):
            return
        ip = (request.META.get('HTTP_X_FORWARDED_FOR') or
              request.META.get('REMOTE_ADDR') or '')[:80]
        clave = hashlib.sha256(
            (ip + '|' + ua).encode('utf-8', 'ignore')).hexdigest()[:40]
        VisitaTienda.objects.create(
            fecha=timezone.localdate(), pagina=str(pagina)[:60], clave=clave)
    except Exception:
        pass
