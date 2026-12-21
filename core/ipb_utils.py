"""Utilidades para reconstruir la cadena de InventarioDiario.

Causa de los stocks negativos en el IPB: `_sincronizar_inventario_dia` solo
reanclaba el inicial cuando la fecha era HOY. Si un día pasado quedaba con
stock_inicial negativo, ese valor se arrastraba a todos los días siguientes
("final = inicial + entradas - ventas") aunque la existencia real fuera
positiva.

La reconstrucción parte de la existencia real del producto y va hacia atrás
restando los movimientos de cada día (entradas − ventas − donaciones − deudas).
Así cada fila queda con inicial/final coherentes y el último día cuadra con
el stock vivo.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal as D

from django.db.models import Q
from django.utils import timezone

from .fechas import rango_fecha_local
from .models import (
    AlmacenStock, Deuda, DetalleVenta, EntradaProducto, InventarioDiario,
    Producto, RetiroDonacion,
)


def dec(valor):
    return D(str(valor or 0))


def _dia(dt):
    return timezone.localtime(dt).date() if dt is not None else None


def _limite(fecha, es_inicio):
    return timezone.make_aware(datetime.combine(
        fecha, time.min if es_inicio else time.max))


def stock_vivo(producto):
    """Existencia real: Producto.stock (modo simple) o AlmacenStock (multi-POS)."""
    stock = dec(producto.stock)
    if stock == 0:
        stock = sum(
            (dec(x.cantidad) for x in AlmacenStock.objects.filter(producto=producto)),
            D('0'))
    return stock


def movimientos_por_dia(producto, desde=None, hasta=None):
    """Movimientos reales por día local.

    Devuelve {date: {'entradas','ventas','donaciones','deudas','neto'}}.
    Se agrupa en Python por fecha local para no depender de DATE() en UTC.
    """
    movs = defaultdict(lambda: {
        'entradas': D('0'), 'ventas': D('0'),
        'donaciones': D('0'), 'deudas': D('0'),
    })

    def filtrar(qs, campo):
        if desde:
            qs = qs.filter(**{f'{campo}__gte': _limite(desde, True)})
        if hasta:
            qs = qs.filter(**{f'{campo}__lte': _limite(hasta, False)})
        return qs

    for e in filtrar(EntradaProducto.objects.filter(producto=producto),
                     'fecha_entrada'):
        movs[_dia(e.fecha_entrada)]['entradas'] += dec(e.cantidad)

    for det in filtrar(DetalleVenta.objects.filter(
            producto=producto, venta__cancelada=False).select_related('venta'),
            'venta__fecha_venta'):
        base = dec(det.cantidad_base) or dec(det.cantidad)
        movs[_dia(det.venta.fecha_venta)]['ventas'] += base

    for r in filtrar(RetiroDonacion.objects.filter(producto=producto),
                     'fecha_retiro'):
        movs[_dia(r.fecha_retiro)]['donaciones'] += dec(r.cantidad)

    for deuda in filtrar(Deuda.objects.filter(producto=producto, tipo='producto'),
                         'fecha_registro'):
        base = dec(deuda.cantidad_base) or dec(deuda.cantidad)
        movs[_dia(deuda.fecha_registro)]['deudas'] += base

    for m in movs.values():
        m['neto'] = m['entradas'] - m['ventas'] - m['donaciones'] - m['deudas']
    return movs


def filas_con_negativo(producto):
    return InventarioDiario.objects.filter(producto=producto).filter(
        Q(stock_inicial__lt=0) | Q(stock_final__lt=0))


def reconstruir(producto, incluir_cerrados=True, desde=None, hasta=None,
                solo_negativos=True, aplicar=False):
    """Recalcula la cadena de inventario diario de un producto.

    Devuelve (cambios, aplicados). `cambios` es una lista de dicts con fecha,
    inicial/final anterior y nuevo. Si `aplicar` es False no graba nada.
    """
    todos = list(InventarioDiario.objects.filter(
        producto=producto).order_by('fecha'))
    if not todos:
        return [], 0
    invs = list(todos)
    if hasta:
        invs = [i for i in invs if i.fecha <= hasta]
    if desde:
        invs = [i for i in invs if i.fecha >= desde]
    if not invs:
        return [], 0

    if solo_negativos and not any(
            dec(i.stock_inicial) < 0 or dec(i.stock_final) < 0 for i in invs):
        return [], 0

    # La cadena se calcula desde el PRIMER día real del producto (no desde
    # el filtro) para no perder los movimientos anteriores a `--desde`.
    por_fecha = {i.fecha: i for i in invs}
    primera = min(i.fecha for i in todos)
    ultima = max(i.fecha for i in todos)
    fin_calculo = max(ultima, timezone.localdate())
    movs = movimientos_por_dia(producto, desde=primera, hasta=fin_calculo)

    saldo = stock_vivo(producto)
    cambios = []
    dia = fin_calculo
    while dia >= primera:
        # saldo = stock_inicial de este día.
        saldo -= movs.get(dia, {}).get('neto', D('0'))
        inv = por_fecha.get(dia)
        if inv is not None and (incluir_cerrados or not inv.cerrado):
            inicial = saldo
            final = inicial + movs.get(dia, {}).get('neto', D('0'))
            cambios.append({
                'inventario': inv,
                'fecha': dia,
                'inicial_antes': inv.stock_inicial,
                'final_antes': inv.stock_final,
                'inicial': inicial,
                'final': final,
                'entradas': movs[dia]['entradas'],
                'ventas': movs[dia]['ventas'],
            })
        dia -= timedelta(days=1)

    aplicados = 0
    if aplicar:
        for c in cambios:
            inv = c['inventario']
            inv.stock_inicial = c['inicial']
            inv.stock_final = c['final']
            inv.entradas = c['entradas']
            inv.ventas = c['ventas']
            inv.save(update_fields=[
                'stock_inicial', 'stock_final', 'entradas', 'ventas'])
            aplicados += 1
    return cambios, aplicados


def stock_inicial_desde_vivo(producto, fecha):
    """Inicial correcto para `fecha` descontando movimientos posteriores.

    Se usa en caliente para reanclar un día abierto con stock negativo sin
    reescribir toda la cadena.
    """
    saldo = stock_vivo(producto)
    movs = movimientos_por_dia(producto, desde=fecha, hasta=timezone.localdate())
    dia = timezone.localdate()
    while dia >= fecha:
        saldo -= movs.get(dia, {}).get('neto', D('0'))
        dia -= timedelta(days=1)
    return saldo
