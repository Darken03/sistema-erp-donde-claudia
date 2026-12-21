"""Cálculo del registro diario de ganancias y del bono por cajera.

CRITERIO DE DEVENGADO: la utilidad se reconoce cuando se entrega la
mercancía, no cuando se cobra.

- Venta de contado: ingreso + costo (costo_unitario_base del detalle).
- Deuda de PRODUCTO: es una venta a crédito. El día que se registra cuenta
  como ingreso (`Deuda.monto`) y se le descuenta su costo
  (`cantidad_base × costo_unitario_base`). Genera utilidad real ese día.
- Abono cobrado después: NO es ingreso nuevo; solo convierte cuenta por
  cobrar en efectivo. Se muestra como «cobranzas» informativo.
- Deuda de DINERO: no es venta (préstamo/anticipo), no genera utilidad.

Todo se filtra por fecha LOCAL para no perder las operaciones de la noche.
Bono: 1% de las ventas del día de cada cajera si supera 200.000 (incluye
sus ventas fiadas).
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal as D

from django.conf import settings
from django.contrib.auth.models import User
from django.db.models import Count, F, Sum, DecimalField
from django.utils import timezone

from .fechas import rango_fecha_local
from .models import (
    AbonoDeuda, BonoCajeraDiario, Deuda, DetalleVenta, Empleado,
    GananciaDiaria, Gasto, InventarioDiario, Producto, Venta,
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
    total_contado = _d(agg['total'])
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

    # Ventas a crédito (devengado): se cuentan al registrar la deuda.
    fiadas_qs = Deuda.objects.filter(
        fecha_registro__gte=inicio, fecha_registro__lte=fin,
        tipo='producto')
    fiadas_agg = fiadas_qs.aggregate(
        monto=Sum('monto'),
        costo=Sum(
            F('cantidad_base') * F('costo_unitario_base'),
            output_field=DecimalField(max_digits=14, decimal_places=2)),
        n=Count('id'),
    )
    ventas_fiadas = _d(fiadas_agg['monto'])
    costo_fiado = _d(fiadas_agg['costo'])
    num_fiadas = fiadas_agg['n'] or 0
    ganancia_fiada = ventas_fiadas - costo_fiado

    total = total_contado + ventas_fiadas
    costo_ventas = costo + costo_fiado

    # Cobros de deudas: informativos, NO suman utilidad (ya se devengó).
    cobranzas = AbonoDeuda.objects.filter(
        fecha__gte=inicio, fecha__lte=fin
    ).aggregate(t=Sum('monto'))['t']
    cobranzas = _d(cobranzas)
    deuda_total = Deuda.objects.filter(
        fecha_registro__lte=fin).aggregate(t=Sum('monto'))['t']
    abono_total = AbonoDeuda.objects.filter(
        fecha__lte=fin).aggregate(t=Sum('monto'))['t']
    deuda_pendiente = max(
        D('0'), _d(deuda_total) - _d(abono_total))

    gastos = Gasto.objects.filter(
        fecha_gasto__gte=inicio, fecha_gasto__lte=fin
    ).aggregate(t=Sum(F('cantidad_efectivo') + F('cantidad_transferencia')))['t']
    gastos = _d(gastos)

    bruta = total - costo_ventas
    neta = bruta - gastos
    num_operaciones = num_ventas + num_fiadas
    ticket = (total / num_operaciones) if num_operaciones else D('0')
    margen = ((bruta / total) * 100) if total else D('0')
    canceladas = ventas_qs.filter(cancelada=True).count()

    umbral = D(settings.BONO_VENTAS_UMBRAL)
    porcentaje = D(settings.BONO_VENTAS_PORCENTAJE)

    # Estudio por cajera: ventas de contado + ventas fiadas que registró.
    ventas_usuario = defaultdict(lambda: {'total': D('0'), 'n': 0})
    for fila in activas.values('cajero_id').annotate(
            total=Sum('total'), n=Count('id')):
        if fila['cajero_id']:
            ventas_usuario[fila['cajero_id']]['total'] += _d(fila['total'])
            ventas_usuario[fila['cajero_id']]['n'] += fila['n']
    for fila in fiadas_qs.values('registrada_por_id').annotate(
            total=Sum('monto'), n=Count('id')):
        uid = fila['registrada_por_id']
        if uid:
            ventas_usuario[uid]['total'] += _d(fila['total'])
            ventas_usuario[uid]['n'] += fila['n']

    user_ids = list(ventas_usuario)
    usuarios = {u.pk: u for u in User.objects.filter(pk__in=user_ids)}
    empleados = {
        e.user_id: e for e in Empleado.objects.filter(user_id__in=user_ids)
    }

    bonos = []
    bono_total = D('0')
    for uid, datos in sorted(
            ventas_usuario.items(), key=lambda kv: kv[1]['total'], reverse=True):
        user = usuarios.get(uid)
        emp = empleados.get(uid)
        if emp is not None:
            nombre = emp.nombre_completo
        elif user is not None:
            nombre = (user.get_full_name() or user.username).strip()
        else:
            nombre = 'Cajera eliminada'
        vendido = datos['total']
        bono = (vendido * porcentaje) if vendido > umbral else D('0')
        bono_total += bono
        bonos.append({
            'empleado': emp,
            'empleado_nombre': nombre,
            'total_ventas': vendido,
            'num_ventas': datos['n'],
            'supera': vendido > umbral,
            'bono': bono,
        })

    valores = {
        'fecha': fecha,
        'num_ventas': num_ventas,
        'num_canceladas': canceladas,
        'total_ventas': total,
        'ventas_contado': total_contado,
        'ventas_fiadas': ventas_fiadas,
        'cobranzas_deudas': cobranzas,
        'deuda_pendiente': deuda_pendiente,
        'efectivo': efectivo,
        'transferencia': transferencia,
        'cambio': cambio,
        'costo_ventas': costo_ventas,
        'costo_fiado': costo_fiado,
        'ganancia_fiada': ganancia_fiada,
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


def detalle_productos_dia(fecha):
    """Ventas del día por producto, con cantidades, stocks, precios y utilidad.

    Incluye ventas de contado y ventas fiadas (devengado) para que el detalle
    cuadre con `ganancia_neta`. El precio de venta es el promedio ponderado
    cobrado ese día y el costo es la foto congelada en cada movimiento.
    """
    inicio, fin = rango_fecha_local(fecha)
    filas = {}

    def fila_de(producto):
        if producto.id not in filas:
            filas[producto.id] = {
                'producto': producto,
                'cantidad_contado': D('0'),
                'cantidad_fiado': D('0'),
                'unidades': D('0'),       # unidades de presentación
                'ingreso_contado': D('0'),
                'ingreso_fiado': D('0'),
                'costo_contado': D('0'),
                'costo_fiado': D('0'),
                'precio_venta_sum': D('0'),
            }
        return filas[producto.id]

    for det in DetalleVenta.objects.filter(
            venta__fecha_venta__gte=inicio, venta__fecha_venta__lte=fin,
            venta__cancelada=False).select_related('producto'):
        if det.producto_id is None:
            continue
        fila = fila_de(det.producto)
        base = _d(det.cantidad_base) or _d(det.cantidad)
        unidades = _d(det.cantidad)
        fila['cantidad_contado'] += base
        fila['unidades'] += unidades
        fila['ingreso_contado'] += _d(det.subtotal)
        fila['costo_contado'] += base * _d(det.costo_unitario_base)
        fila['precio_venta_sum'] += _d(det.precio_unitario) * unidades

    for deuda in Deuda.objects.filter(
            fecha_registro__gte=inicio, fecha_registro__lte=fin,
            tipo='producto', producto__isnull=False).select_related('producto'):
        fila = fila_de(deuda.producto)
        base = _d(deuda.cantidad_base) or _d(deuda.cantidad)
        unidades = _d(deuda.cantidad)
        fila['cantidad_fiado'] += base
        fila['unidades'] += unidades
        fila['ingreso_fiado'] += _d(deuda.monto)
        fila['costo_fiado'] += base * _d(deuda.costo_unitario_base)
        fila['precio_venta_sum'] += _d(deuda.precio_unitario) * unidades

    stocks_dia = {
        i.producto_id: i.stock_final
        for i in InventarioDiario.objects.filter(fecha=fecha)
    }

    resultado = []
    for fila in filas.values():
        cantidad = fila['cantidad_contado'] + fila['cantidad_fiado']
        ingreso = fila['ingreso_contado'] + fila['ingreso_fiado']
        costo = fila['costo_contado'] + fila['costo_fiado']
        ganancia = ingreso - costo
        producto = fila['producto']
        resultado.append({
            'producto': producto,
            'cantidad': cantidad,
            'cantidad_contado': fila['cantidad_contado'],
            'cantidad_fiado': fila['cantidad_fiado'],
            'stock_dia': stocks_dia.get(producto.id, producto.stock),
            'stock_actual': producto.stock,
            'precio_venta': (
                fila['precio_venta_sum'] / fila['unidades']
                if fila['unidades'] else D('0')),
            'precio_costo': (costo / cantidad) if cantidad else D('0'),
            'ingreso': ingreso,
            'costo': costo,
            'ganancia': ganancia,
            'margen': ((ganancia / ingreso) * 100) if ingreso else D('0'),
        })
    return sorted(resultado, key=lambda r: r['cantidad'], reverse=True)
