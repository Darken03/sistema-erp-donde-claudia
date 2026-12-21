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
