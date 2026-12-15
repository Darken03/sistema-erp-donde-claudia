"""Middleware de frescura para las vistas HTML.

En CPanel (CloudLinux + LiteSpeed + Passenger) el navegador puede servir una
página guardada en su caché o restaurada desde bfcache al volver atrás, y el
usuario ve datos viejos hasta pulsar F5. Antes solo algunas vistas llevaban
@never_cache; aquí se aplica a TODO el HTML para que la interfaz siempre
muestre información del servidor.

NO toca los archivos estáticos (CSS/JS/imágenes): esos se versionan con
STATIC_VERSION. El modo offline del POS (cola en localStorage) sigue intacto.
"""


class NoCacheHTMLMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        content_type = response.headers.get('Content-Type', '') or ''
        if content_type.startswith('text/html'):
            # no-store evita incluso la copia en disco; must-revalidate cubre
            # proxies intermedios y el cierre/reapertura de la pestaña.
            response.headers['Cache-Control'] = (
                'no-store, no-cache, must-revalidate, max-age=0, private'
            )
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
        return response
