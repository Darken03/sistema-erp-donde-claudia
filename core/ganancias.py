"""Cálculo del registro diario de ganancias y del bono por cajera.

Ganancia real = ventas cobradas − costo de lo vendido (costo_unitario_base
congelado en cada detalle) − gastos del día. Todo por fecha LOCAL para no
perder las operaciones de la noche cubana.

Bono: si una cajera vende más de BONO_VENTAS_UMBRAL en el día, recibe
BONO_VENTAS_PORCENTAJE sobre el total de SUS ventas (por defecto 1% sobre
200.000). Si no supera el umbral, bono = 0.
"""
from datetime import timedelta
from decimal import Decimal as D

from django.conf import settings
from django.contrib.auth.models import User
from django.db.models import Count, F, Sum, DecimalField
from django.utils import timezone

from .fechas import rango_fecha_local
from .models import (
    BonoCajeraDiario, DetalleVenta, Empleado, GananciaDiaria, Gasto, Venta,
)


def _d(valor):
    return D(str(valor or 0))


def calcular_dia(fecha, aplicar=True):
    """Calcula (y opcionalmente guarda) las ganancias y bonos de una fecha."""
    inicio, fin = rango_fecha_local(fecha)
    ventas_qs = Venta.objects.filter(
        fecha_venta__gte=inicio, fecha_venta__lte=fin)
    activas = ventas_qs.filter(cancelada=False)
    agg = activas.aggregate(
        total=Sum('total'),
        ef=Sum('monto_recibido'),
        tr=Sum('monto_transferencia'),
        cambio=Sum('cambio'),
        n=Count('id'),
    )
    total = _d(agg['total'])
    num_ventas = agg['n'] or 0
    efectivo = _d(agg['ef'])
    transferencia = _d(agg['tr'])
    cambio = _d(agg['cambio'])

    costo = DetalleVenta.objects.filter(
        venta__fecha_venta__gte=inicio, venta__fecha_venta__lte=fin,
        venta__cancelada=False
    ).aggregate(c=Sum(
        F('cantidad_base') * F('costo_unitario_base'),
        output_field=DecimalField(max_digits=14, decimal_places=2),
    ))['c'] or D('0')
    costo = _d(costo)

    gastos = Gasto.objects.filter(
        fecha_gasto__gte=inicio, fecha_gasto__lte=fin
    ).aggregate(t=Sum(F('cantidad_efectivo') + F('cantidad_transferencia')))['t']
    gastos = _d(gastos)

    bruta = total - costo
    neta = bruta - gastos
    ticket = (total / num_ventas) if num_ventas else D('0')
    margen = ((bruta / total) * 100) if total else D('0')
    canceladas = ventas_qs.filter(cancelada=True).count()

    umbral = D(settings.BONO_VENTAS_UMBRAL)
    porcentaje = D(settings.BONO_VENTAS_PORCENTAJE)

    # Estudio por cajera sobre SUS ventas del día (fecha local).
    por_cajera = list(activas.values('cajero_id').annotate(
        total=Sum('total'), n=Count('id')).order_by('-total'))
    user_ids = [f['cajero_id'] for f in por_cajera if f['cajero_id']]
    usuarios = {u.pk: u for u in User.objects.filter(pk__in=user_ids)}
    empleados = {
        e.user_id: e for e in Empleado.objects.filter(user_id__in=user_ids)
    }

    bonos = []
    bono_total = D('0')
    for fila in por_cajera:
        user = usuarios.get(fila['cajero_id'])
        emp = empleados.get(fila['cajero_id'])
        if emp is not None:
            nombre = emp.nombre_completo
        elif user is not None:
            nombre = (user.get_full_name() or user.username).strip()
        else:
            nombre = 'Cajera eliminada'
        vendido = _d(fila['total'])
        bono = (vendido * porcentaje) if vendido > umbral else D('0')
        bono_total += bono
        bonos.append({
            'empleado': emp,
            'empleado_nombre': nombre,
            'total_ventas': vendido,
            'num_ventas': fila['n'],
            'supera': vendido > umbral,
            'bono': bono,
        })

    valores = {
        'fecha': fecha,
        'num_ventas': num_ventas,
        'num_canceladas': canceladas,
        'total_ventas': total,
        'efectivo': efectivo,
        'transferencia': transferencia,
        'cambio': cambio,
        'costo_ventas': costo,
        'ganancia_bruta': bruta,
        'gastos': gastos,
        'ganancia_neta': neta,
        'ticket_promedio': ticket,
        'margen_porcentaje': margen,
        'bono_total': bono_total,
    }

    registro = None
    if aplicar:
        registro, _ = GananciaDiaria.objects.update_or_create(
            fecha=fecha, defaults=valores)
        conservados = []
        for b in bonos:
            if b['empleado'] is not None:
                obj, _ = BonoCajeraDiario.objects.update_or_create(
                    fecha=fecha, empleado=b['empleado'],
                    defaults={
                        'empleado_nombre': b['empleado_nombre'],
                        'total_ventas': b['total_ventas'],
                        'umbral': umbral,
                        'porcentaje': porcentaje,
                        'bono': b['bono'],
                    })
            else:
                obj = BonoCajeraDiario.objects.filter(
                    fecha=fecha, empleado__isnull=True,
                    empleado_nombre=b['empleado_nombre']).first()
                if obj is None:
                    obj = BonoCajeraDiario(
                        fecha=fecha, empleado=None,
                        empleado_nombre=b['empleado_nombre'])
                obj.total_ventas = b['total_ventas']
                obj.umbral = umbral
                obj.porcentaje = porcentaje
                obj.bono = b['bono']
                obj.save()
            conservados.append(obj.pk)
        BonoCajeraDiario.objects.filter(fecha=fecha).exclude(
            pk__in=conservados).delete()

    return {
        **valores,
        'registro': registro,
        'bonos': bonos,
        'umbral': umbral,
        'porcentaje': porcentaje,
    }


def calcular_rango(desde, hasta, aplicar=True):
    resultados = []
    dia = desde
    while dia <= hasta:
        resultados.append(calcular_dia(dia, aplicar=aplicar))
        dia += timedelta(days=1)
    return resultados
