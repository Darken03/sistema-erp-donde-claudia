"""Rango local de un día (America/Havana).

En MySQL `DATE(campo)` se evalúa en UTC: las operaciones de la noche cubana
(19:00-23:59 local) caen en el día siguiente UTC. Todas las consultas de
IPB/ganancias/arqueos usan este rango en vez de `__date=`.
"""
from datetime import datetime, time

from django.utils import timezone


def rango_fecha_local(fecha):
    inicio = timezone.make_aware(datetime.combine(fecha, time.min))
    fin = timezone.make_aware(datetime.combine(fecha, time.max))
    return inicio, fin


def rango_mes_local(fecha):
    """Rango [inicio, fin] consciente de zona para el MES local de `fecha`."""
    import calendar
    primer = fecha.replace(day=1)
    ultimo_dia = calendar.monthrange(fecha.year, fecha.month)[1]
    ultimo = fecha.replace(day=ultimo_dia)
    return rango_fecha_local(primer)[0], rango_fecha_local(ultimo)[1]


def rango_ano_local(fecha):
    """Rango [inicio, fin] consciente de zona para el AÑO local de `fecha`."""
    primer = fecha.replace(month=1, day=1)
    ultimo = fecha.replace(month=12, day=31)
    return rango_fecha_local(primer)[0], rango_fecha_local(ultimo)[1]
