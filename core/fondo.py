"""Fondo de caja de la categoría consignada a un proveedor.

El 100% de las ventas de los productos de esa categoría se acumula como
dinero a entregar al proveedor. Las ventas siguen contando normalmente en
Ganancias; este fondo es un control del saldo a pagar.

El saldo se calcula en vivo desde las ventas reales (no canceladas) menos
los retiros registrados, así cualquier edición o cancelación se refleja
automáticamente.
"""
from decimal import Decimal as D

from .models import (
    ConfiguracionTienda, DetalleVenta, RetiroFondoProveedor,
)


def _d(valor):
    return D(str(valor or 0))


def estado_fondo_proveedor():
    cfg = ConfiguracionTienda.get_solo()
    categoria = cfg.categoria_fondo
    if categoria is None:
        return {
            'categoria': None,
            'ingresos': [],
            'pendientes': [],
            'retiros': [],
            'total_ingresos': D('0'),
            'total_retiros': D('0'),
            'saldo': D('0'),
        }

    detalles = list(DetalleVenta.objects.filter(
        venta__cancelada=False, producto__categoria=categoria
    ).select_related('venta', 'producto', 'venta__cajero').order_by(
        '-venta__fecha_venta', '-id'))
    total_ingresos = sum((_d(d.subtotal) for d in detalles), D('0'))

    retiros = list(RetiroFondoProveedor.objects.filter(
        categoria=categoria
    ).select_related('registrado_por').order_by('-fecha'))
    total_retiros = sum((_d(r.monto) for r in retiros), D('0'))
    saldo = total_ingresos - total_retiros

    # Liquidación FIFO: los retiros cubren primero las ventas más antiguas.
    # El listado de pendientes solo muestra lo que aún no se ha pagado.
    por_liquidar = max(D('0'), total_retiros)
    pendientes = []
    for det in reversed(detalles):
        monto = _d(det.subtotal)
        if por_liquidar >= monto:
            por_liquidar -= monto
            continue
        resto = monto - por_liquidar
        por_liquidar = D('0')
        pendientes.append({
            'detalle': det,
            'monto': monto,
            'saldo_pendiente': resto,
        })
    pendientes.reverse()  # más recientes primero, como el resto de listados

    return {
        'categoria': categoria,
        'ingresos': detalles,
        'pendientes': pendientes,
        'retiros': retiros,
        'total_ingresos': total_ingresos,
        'total_retiros': total_retiros,
        'saldo': saldo,
    }
