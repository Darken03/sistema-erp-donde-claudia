"""Cálculo del esperado del arqueo y sincronización de su «foto».

El arqueo guarda el esperado en el momento de declararlo para que el cajero
no lo vea. Si después cambia una venta (método de pago, monto, cancelación),
seguir vendiendo o se registra un gasto/abono, esa foto queda vieja y el
admin ve un número distinto del que realmente tiene el sistema.

Aquí están las funciones que calculan el esperado real y las que actualizan
la foto guardada. Se importan desde views.py para no duplicar la fórmula.
"""
from decimal import Decimal as D

from django.db.models import Count, Q, Sum

from .models import AbonoDeuda


def abonos_de_turno(turno):
    """Abonos cobrados en este turno (por FK turno o por el cajero mientras estuvo abierto)."""
    q = Q(turno=turno)
    # Si el empleado fue borrado, su FK quedó en NULL: solo se pueden usar
    # los abonos vinculados directamente al turno.
    if turno.empleado_id and turno.empleado:
        q = q | (
            Q(turno__isnull=True, registrada_por=turno.empleado.user,
              fecha__gte=turno.fecha_apertura)
            & (Q(fecha__lte=turno.fecha_cierre) if turno.fecha_cierre else Q())
        )
    return AbonoDeuda.objects.filter(q).select_related(
        'deuda__deudor', 'registrada_por').order_by('-fecha')


def resumen_turno(turno):
    """Esperado del turno por método (ventas − gastos del turno) y deudas cobradas aparte.

    Efectivo esperado = Σ monto_recibido − Σ cambio − gastos en efectivo.
    Transferencia esperada = Σ monto_transferencia − gastos por transferencia.
    Deudas cobradas = Σ abonos del turno (siempre aparte de las ventas).
    """
    agg = turno.ventas.filter(cancelada=False).aggregate(
        ef=Sum('monto_recibido'), tr=Sum('monto_transferencia'),
        cb=Sum('cambio'), tot=Sum('total'), n=Count('id'),
    )
    ef = (agg['ef'] or D('0')) - (agg['cb'] or D('0'))
    tr = agg['tr'] or D('0')
    gagg = turno.gastos.aggregate(
        ef=Sum('cantidad_efectivo'), tr=Sum('cantidad_transferencia'))
    gef = gagg['ef'] or D('0')
    gtr = gagg['tr'] or D('0')
    ab_agg = abonos_de_turno(turno).aggregate(
        tot=Sum('monto'),
        ef=Sum('monto', filter=Q(metodo='efectivo')),
        tr=Sum('monto', filter=Q(metodo='transferencia')),
        n=Count('id'),
    )
    ab_ef = ab_agg['ef'] or D('0')
    ab_tr = ab_agg['tr'] or D('0')
    ab_tot = ab_agg['tot'] or D('0')
    return {
        'num_ventas': agg['n'] or 0,
        'total_ventas': agg['tot'] or D('0'),
        'ventas_efectivo': ef,
        'ventas_transferencia': tr,
        'gastos_efectivo': gef,
        'gastos_transferencia': gtr,
        'esperado_efectivo': ef - gef,
        'esperado_transferencia': tr - gtr,
        'deudas_cobradas': ab_tot,
        'deudas_efectivo': ab_ef,
        'deudas_transferencia': ab_tr,
        'num_deudas_cobradas': ab_agg['n'] or 0,
    }


CAMPOS_ESPERADO = (
    'esperado_efectivo',
    'esperado_transferencia',
    'esperado_deudas',
    'esperado_deudas_efectivo',
    'esperado_deudas_transferencia',
)


def valores_esperado(turno, resumen=None):
    """Valores que debería tener la foto del arqueo, con el fondo incluido."""
    r = resumen or resumen_turno(turno)
    arqueo = getattr(turno, 'arqueo', None)
    fondo = (arqueo.fondo_inicial or D('0')) if arqueo is not None else D('0')
    return {
        'esperado_efectivo': r['esperado_efectivo'] + fondo,
        'esperado_transferencia': r['esperado_transferencia'],
        'esperado_deudas': r['deudas_cobradas'],
        'esperado_deudas_efectivo': r['deudas_efectivo'],
        'esperado_deudas_transferencia': r['deudas_transferencia'],
    }


def diferencias_arqueo(turno):
    """Diferencias entre la foto guardada y el esperado real actual."""
    arqueo = getattr(turno, 'arqueo', None)
    if arqueo is None:
        return {}
    real = valores_esperado(turno)
    return {
        campo: (getattr(arqueo, campo) or D('0')) - real[campo]
        for campo in CAMPOS_ESPERADO
    }


def sincronizar_esperado(turno, origen=''):
    """Actualiza la foto del esperado tras un cambio en ventas/gastos/abonos.

    - arqueo en borrador o declarado: se recalcula (lo ve el admin al revisar).
    - arqueo confirmado (turno cerrado): no se reescribe el historial; se
      marca `desincronizado` para que salte el aviso al revisar.
    Devuelve True si se recalculó, False si no había nada que hacer.
    """
    if turno is None:
        return False
    arqueo = getattr(turno, 'arqueo', None)
    if arqueo is None:
        return False
    diffs = diferencias_arqueo(turno)
    if not any(diffs.values()):
        return False
    if arqueo.estado == 'confirmado':
        if not arqueo.desincronizado:
            arqueo.desincronizado = True
            arqueo.save(update_fields=['desincronizado'])
        return False
    vals = valores_esperado(turno)
    for campo in CAMPOS_ESPERADO:
        setattr(arqueo, campo, vals[campo])
    arqueo.save(update_fields=list(CAMPOS_ESPERADO))
    return True
