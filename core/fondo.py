"""Fondo de caja de la categoría consignada a un proveedor.

El 100% de las ventas de los productos de esa categoría se acumula como
dinero a entregar al proveedor. Si un producto de la categoría sale a
DEUDA, todavía no entra al fondo: se registra cuando el cliente abona
la deuda (AbonoDeuda), por el monto efectivamente cobrado.

Las ventas siguen contando normalmente en Ganancias; este fondo controla
el saldo a pagar. El saldo se calcula en vivo desde las ventas y abonos
reales menos los retiros registrados.
"""
from decimal import Decimal as D

from .models import (
    AbonoDeuda, ConfiguracionTienda, DetalleVenta, RetiroFondoProveedor,
)


def _d(valor):
    return D(str(valor or 0))


def estado_fondo_proveedor():
    cfg = ConfiguracionTienda.get_solo()
    categoria = cfg.categoria_fondo
    vacio = {
        'categoria': None,
        'ingresos': [],
        'pendientes': [],
        'retiros': [],
        'total_ventas': D('0'),
        'total_abonos': D('0'),
        'total_ingresos': D('0'),
        'total_retiros': D('0'),
        'saldo': D('0'),
    }
    if categoria is None:
        return vacio

    ingresos = []
    for det in DetalleVenta.objects.filter(
            venta__cancelada=False, producto__categoria=categoria
    ).select_related('venta', 'producto'):
        ingresos.append({
            'id': det.pk,
            'fecha': det.venta.fecha_venta,
            'origen': f'Venta {det.venta.numero_venta}',
            'descripcion': det.producto.nombre,
            'cantidad': det.cantidad,
            'monto': _d(det.subtotal),
            'tipo': 'venta',
        })
    total_ventas = sum((i['monto'] for i in ingresos), D('0'))

    # Deudas de productos de la categoría: entran al fondo al COBRARSE.
    abonos_qs = AbonoDeuda.objects.filter(
        deuda__producto__categoria=categoria
    ).select_related('deuda', 'deuda__producto', 'deuda__deudor')
    for ab in abonos_qs:
        ingresos.append({
            'id': ab.pk,
            'fecha': ab.fecha,
            'origen': f'Abono deuda {ab.deuda.numero_deuda}',
            'descripcion': (
                f'{ab.deuda.producto.nombre} · {ab.deuda.deudor.nombre_display}'
            ),
            'cantidad': None,
            'monto': _d(ab.monto),
            'tipo': 'abono',
        })
    total_abonos = sum(
        (_d(ab.monto) for ab in abonos_qs), D('0'))
    total_ingresos = total_ventas + total_abonos

    retiros = list(RetiroFondoProveedor.objects.filter(
        categoria=categoria
    ).select_related('registrado_por').order_by('-fecha'))
    total_retiros = sum((_d(r.monto) for r in retiros), D('0'))
    saldo = total_ingresos - total_retiros

    # Más recientes primero para mostrar; orden cronológico para liquidar.
    ingresos.sort(key=lambda i: (i['fecha'], i['id']), reverse=True)
    por_liquidar = max(D('0'), total_retiros)
    pendientes = []
    for item in reversed(ingresos):
        monto = item['monto']
        if por_liquidar >= monto:
            por_liquidar -= monto
            continue
        resto = monto - por_liquidar
        por_liquidar = D('0')
        pendientes.append({**item, 'saldo_pendiente': resto})
    pendientes.reverse()

    return {
        'categoria': categoria,
        'ingresos': ingresos,
        'pendientes': pendientes,
        'retiros': retiros,
        'total_ventas': total_ventas,
        'total_abonos': total_abonos,
        'total_ingresos': total_ingresos,
        'total_retiros': total_retiros,
        'saldo': saldo,
    }
