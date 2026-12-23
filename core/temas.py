"""Calendario de temáticas visuales automáticas (store, POS y administración).

Todo se decide por fecha LOCAL (America/Havana). No hay archivos que haya que
borrar ni editar cuando pasa una festividad: el tema activo se calcula en cada
petición y, fuera de los rangos, se usa el tema normal del sistema.

La Navidad 2026 termina el 03/01/2027 inclusive; a partir del 04/01/2027 el
sitio vuelve al tema normal hasta la siguiente fecha del calendario.
"""
from datetime import date, timedelta

from django.utils import timezone

TEMA_NORMAL = {
    'clave': '',
    'nombre': 'Normal',
    'emoji': '',
    'color': '#6f53d9',
    'color2': '#8a6cf0',
    'activo': False,
    'inicio': None,
    'fin': None,
}


def _pascua(ano):
    """Domingo de Pascua (algoritmo anónimo gregoriano)."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


def _cuarto_jueves(ano, mes):
    d = date(ano, mes, 1)
    offset = (3 - d.weekday()) % 7  # jueves = 3
    return d + timedelta(days=offset + 21)


def _segundo_domingo(ano, mes):
    d = date(ano, mes, 1)
    offset = (6 - d.weekday()) % 7  # domingo = 6
    return d + timedelta(days=offset + 7)


def _tercer_domingo(ano, mes):
    return _segundo_domingo(ano, mes) + timedelta(days=7)


def _rangos(ano):
    """(clave, nombre, emoji, color, color2, inicio, fin) para un año."""
    pascua = _pascua(ano)
    accion = _cuarto_jueves(ano, 11)
    return [
        ('navidad', 'Navidad', '🎄', '#c62828', '#1b7a4b',
         date(ano, 12, 1), date(ano + 1, 1, 3)),
        ('dia_muertos', 'Día de Muertos', '💀', '#7c3aed', '#e8641b',
         date(ano, 10, 31), date(ano, 11, 2)),
        ('halloween', 'Halloween', '🎃', '#e8641b', '#7c3aed',
         date(ano, 10, 20), date(ano, 10, 30)),
        ('accion_gracia', 'Acción de Gracias', '🦃', '#b45309', '#92400e',
         accion - timedelta(days=1), accion + timedelta(days=3)),
        ('carnaval', 'Carnaval', '🎭', '#d946ef', '#06b6d4',
         pascua - timedelta(days=49), pascua - timedelta(days=47)),
        ('semana_santa', 'Semana Santa', '✝️', '#6d28d9', '#a16207',
         pascua - timedelta(days=7), pascua + timedelta(days=1)),
        ('san_valentin', 'San Valentín', '💘', '#e11d48', '#f43f5e',
         date(ano, 2, 12), date(ano, 2, 15)),
        ('dia_madres', 'Día de las Madres', '💐', '#db2777', '#f472b6',
         date(ano, 5, 8), date(ano, 5, 10)),
        ('dia_padres', 'Día de los Padres', '👔', '#1d4ed8', '#0284c7',
         _tercer_domingo(ano, 6) - timedelta(days=2),
         _tercer_domingo(ano, 6)),
        ('dia_nino', 'Día del Niño', '🎈', '#f59e0b', '#ec4899',
         date(ano, 6, 1), date(ano, 6, 1)),
    ]


def tema_actual(fecha=None):
    """Devuelve el tema vigente para `fecha` (o hoy en hora local)."""
    if fecha is None:
        fecha = timezone.localdate()
    elif isinstance(fecha, date) is False:
        fecha = timezone.localdate()

    candidatos = []
    for ano in (fecha.year - 1, fecha.year, fecha.year + 1):
        candidatos.extend(_rangos(ano))
    # Navidad tiene prioridad sobre cualquier otro rango (cruza Año Nuevo).
    orden = {'navidad': 0, 'dia_muertos': 1, 'halloween': 2}
    for clave, nombre, emoji, color, color2, ini, fin in sorted(
            candidatos, key=lambda r: orden.get(r[0], 5)):
        if ini <= fecha <= fin:
            return {
                'clave': clave,
                'nombre': nombre,
                'emoji': emoji,
                'color': color,
                'color2': color2,
                'activo': True,
                'inicio': ini,
                'fin': fin,
            }
    return dict(TEMA_NORMAL)


def es_navidad(fecha=None):
    return tema_actual(fecha)['clave'] == 'navidad'
