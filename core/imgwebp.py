"""Imágenes de la tienda servidas SIEMPRE en .webp al cliente.

`url_webp(url)`: dada una URL de MEDIA (/media/categorias/x.png),
devuelve la URL del equivalente .webp:

- La primera vez convierte el archivo con PIL y lo deja cacheado en
  ``MEDIA_ROOT/webp_cache/<misma ruta>.webp``.
- Las siguientes solo comprueban que exista (un stat, barato).
- Si la imagen ya es .webp (o no es convertible/desconocida) se
  devuelve tal cual.
- Ante CUALQUIER problema devuelve la URL original: la tienda nunca
  se rompe por una conversión fallida.

PNG con transparencia: WEBP soporta alfa, se conserva.
GIF animado: NO se convierte (se sirve original).
"""
import os

from django.conf import settings

CONVERTIBLES = {'.png', '.jpg', '.jpeg', '.bmp'}


def url_webp(url):
    """URL en .webp (convierte y cachea en disco si hace falta)."""
    try:
        if not url:
            return url
        texto = str(url)
        limpio = texto.split('?', 1)[0]
        ext = os.path.splitext(limpio)[1].lower()
        if ext not in CONVERTIBLES:
            return texto  # ya .webp, gif o desconocido → tal cual
        media_url = getattr(settings, 'MEDIA_URL', '/media/')
        if not limpio.startswith(media_url):
            return texto  # fuera de MEDIA (estáticos, externos) → tal cual
        ruta_rel = limpio[len(media_url):]
        origen = os.path.join(settings.MEDIA_ROOT, ruta_rel.replace('/', os.sep))
        if not os.path.isfile(origen):
            return texto
        destino_rel = os.path.join(
            'webp_cache', os.path.splitext(ruta_rel)[0] + '.webp')
        destino = os.path.join(settings.MEDIA_ROOT, destino_rel)
        if not os.path.isfile(destino):
            from PIL import Image
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            with Image.open(origen) as im:
                if ext == '.bmp' or im.mode not in ('RGB', 'RGBA', 'LA', 'PA'):
                    im = im.convert('RGBA' if 'A' in (im.mode or '') else 'RGB')
                im.save(destino, 'WEBP', quality=85, method=6)
        return media_url + destino_rel.replace(os.sep, '/')
    except Exception:
        return url
