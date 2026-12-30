"""Filtro webp: sirve la imagen convertida a .webp (con caché en disco)."""
from django import template

from core.imgwebp import url_webp

register = template.Library()


@register.filter
def webp(url):
    return url_webp(url)
