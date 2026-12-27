"""Calendario de temáticas visuales automáticas (store, POS, mostrador y admin).

Todo se decide por fecha LOCAL (America/Havana). No hay archivos que haya que
borrar ni editar cuando pasa una festividad: el tema activo se calcula en cada
petición y, fuera de los rangos, se usa el tema normal del sistema.

Rangos: la mayoría de las festividades cubren 3 días antes y 3 después
(excepto donde dos fiestas vecinas se solapan, para que cada una tenga su
espacio). La Navidad 2026 termina el 03/01/2027 inclusive; a partir del
04/01/2027 el sitio vuelve al tema normal hasta la siguiente fecha.
"""
from datetime import date, timedelta

from django.utils import timezone

TEMA_NORMAL = {
    'clave': '',
    'nombre': 'Normal',
    'emoji': '',
    'emojis': [],
    'color': '#6f53d9',
    'color2': '#8a6cf0',
    'activo': False,
    'inicio': None,
    'fin': None,
}

EMOJIS_POR_TEMA = {
    'navidad': ['🎄', '⭐', '🎁', '❄️', '🔔', '🦌', '✨'],
    'ano_nuevo': ['🎆', '🎇', '🥂', '✨', '🎉', '🎊'],
    'halloween': ['🎃', '👻', '🦇', '🍬', '🕷️', '🕯️'],
    'dia_muertos': ['💀', '💐', '🕯️', '🦋', '🌼', '✨'],
    'accion_gracia': ['🦃', '🍂', '🥧', '🍁', '🌾', '✨'],
    'san_valentin': ['💘', '❤️', '🌹', '💌', '💕', '✨'],
    'carnaval': ['🎭', '🎉', '🎊', '🪅', '🎈', '✨'],
    'semana_santa': ['✝️', '🕊️', '🕯️', '🌿', '✨'],
    'dia_madres': ['💐', '💖', '🌸', '🎁', '🌷', '✨'],
    'dia_nino': ['🎈', '🎁', '🧸', '🎠', '🍭', '✨'],
    'dia_padres': ['👔', '🤝', '🎉', '🎁', '⭐', '✨'],
    'dia_rebelion': ['🇨🇺', '⭐', '🎉', '🎊', '✨'],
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


def _tercer_domingo(ano, mes):
    d = date(ano, mes, 1)
    offset = (6 - d.weekday()) % 7  # domingo = 6
    return d + timedelta(days=offset + 14)


def _alrededor(centro, antes=3, despues=3):
    return centro - timedelta(days=antes), centro + timedelta(days=despues)


def _rangos(ano):
    """(clave, nombre, emoji, color, color2, inicio, fin) para un año."""
    pascua = _pascua(ano)
    accion = _cuarto_jueves(ano, 11)
    padres = _tercer_domingo(ano, 6)
    sv_ini, sv_fin = _alrededor(date(ano, 2, 14))
    mad_ini, mad_fin = _alrededor(date(ano, 5, 10))
    nin_ini, nin_fin = _alrededor(date(ano, 6, 1))
    reb_ini, reb_fin = _alrededor(date(ano, 7, 26))
    acc_ini, acc_fin = _alrededor(accion)
    pad_ini, pad_fin = _alrededor(padres)
    return [
        # Navidad + fin de año: 01/12 → 03/01 del año siguiente.
        ('navidad', 'Navidad', '🎄', '#c62828', '#1b7a4b',
         date(ano, 12, 1), date(ano + 1, 1, 3)),
        ('ano_nuevo', 'Año Nuevo', '🎆', '#1d4ed8', '#f59e0b',
         date(ano + 1, 1, 1), date(ano + 1, 1, 3)),
        # Octubre-noviembre (sin solaparse entre Halloween y Día de Muertos).
        ('dia_muertos', 'Día de Muertos', '💀', '#7c3aed', '#e8641b',
         date(ano, 10, 31), date(ano, 11, 5)),
        ('halloween', 'Halloween', '🎃', '#e8641b', '#7c3aed',
         date(ano, 10, 28), date(ano, 10, 30)),
        ('accion_gracia', 'Acción de Gracias', '🦃', '#b45309', '#92400e',
         acc_ini, acc_fin),
        # Resto del año (±3 días alrededor de cada fecha).
        ('san_valentin', 'San Valentín', '💘', '#e11d48', '#f43f5e',
         sv_ini, sv_fin),
        ('carnaval', 'Carnaval', '🎭', '#d946ef', '#06b6d4',
         pascua - timedelta(days=50), pascua - timedelta(days=44)),
        ('semana_santa', 'Semana Santa', '✝️', '#6d28d9', '#a16207',
         pascua - timedelta(days=8), pascua + timedelta(days=3)),
        ('dia_madres', 'Día de las Madres', '💐', '#db2777', '#f472b6',
         mad_ini, mad_fin),
        ('dia_nino', 'Día del Niño', '🎈', '#f59e0b', '#ec4899',
         nin_ini, nin_fin),
        ('dia_padres', 'Día de los Padres', '👔', '#1d4ed8', '#0284c7',
         pad_ini, pad_fin),
        ('dia_rebelion', 'Día de la Rebelión', '🇨🇺', '#dc2626', '#1d4ed8',
         reb_ini, reb_fin),
    ]


def tema_actual(fecha=None):
    """Devuelve el tema vigente para `fecha` (o hoy en hora local)."""
    if fecha is None:
        fecha = timezone.localdate()
    elif not isinstance(fecha, date):
        fecha = timezone.localdate()

    candidatos = []
    for ano in (fecha.year - 1, fecha.year, fecha.year + 1):
        candidatos.extend(_rangos(ano))
    prioridad = {'navidad': 0, 'ano_nuevo': 1, 'dia_muertos': 2,
                 'halloween': 3, 'san_valentin': 4, 'semana_santa': 5}
    for clave, nombre, emoji, color, color2, ini, fin in sorted(
            candidatos, key=lambda r: prioridad.get(r[0], 9)):
        if ini <= fecha <= fin:
            emojis = EMOJIS_POR_TEMA.get(clave, [emoji] if emoji else [])
            return {
                'clave': clave,
                'nombre': nombre,
                'emoji': emoji,
                'emojis': emojis,
                'color': color,
                'color2': color2,
                'activo': True,
                'inicio': ini,
                'fin': fin,
            }
    return dict(TEMA_NORMAL)


def es_navidad(fecha=None):
    return tema_actual(fecha)['clave'] == 'navidad'
