"""Corrige stocks negativos del IPB hacia atrás (incluye días cerrados).

El IPB mostraba existencias como -2 o -7 aunque el producto tenía 2 o 7.
La causa: un stock_inicial negativo quedaba congelado y se arrastraba día
por día. Este comando reconstruye la cadena completa desde la existencia
real actual, restando los movimientos de cada día local.

Uso en el servidor:

    python manage.py reparar_ipb_negativos            # simulate (no escribe)
    python manage.py reparar_ipb_negativos --apply    # aplica
    python manage.py reparar_ipb_negativos --apply --producto PRD-0060
    python manage.py reparar_ipb_negativos --apply --desde 2026-11-01
"""
from django.core.management.base import BaseCommand

from core.ipb_utils import filas_con_negativo, reconstruir
from core.models import Producto


class Command(BaseCommand):
    help = 'Reconstruye el InventarioDiario con existencias negativas.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help='Escribe los cambios (por defecto solo simula).')
        parser.add_argument('--producto', help='Código del producto (ej. PRD-0060).')
        parser.add_argument('--desde', help='Fecha inicial YYYY-MM-DD')
        parser.add_argument('--hasta', help='Fecha final YYYY-MM-DD')
        parser.add_argument(
            '--todo', action='store_true',
            help='Recalcula también productos sin negativos (cadena completa).')

    def handle(self, *args, **opts):
        productos = Producto.objects.filter(activo=True)
        if opts['producto']:
            productos = productos.filter(codigo=opts['producto'])
            if not productos.exists():
                self.stderr.write(
                    f'No existe un producto activo con código {opts["producto"]}.')
                return

        total_filas = 0
        total_productos = 0
        for producto in productos:
            if not opts['todo'] and not filas_con_negativo(producto).exists():
                continue
            cambios, aplicados = reconstruir(
                producto,
                incluir_cerrados=True,
                desde=opts['desde'],
                hasta=opts['hasta'],
                solo_negativos=not opts['todo'],
                aplicar=opts['apply'],
            )
            if not cambios:
                continue
            total_productos += 1
            total_filas += len(cambios)
            self.stdout.write(
                f'\n{producto.codigo or "-"} {producto.nombre}: '
                f'{len(cambios)} fila(s)' + (' [APLICADO]' if aplicados else ' [simulación]'))
            for c in cambios:
                self.stdout.write(
                    f"  {c['fecha']}: ini {c['inicial_antes']} -> {c['inicial']} | "
                    f"fin {c['final_antes']} -> {c['final']}")

        modo = 'APLICADO' if opts['apply'] else 'simulación (usa --apply para grabar)'
        self.stdout.write(self.style.SUCCESS(
            f'\n{modo}: {total_productos} producto(s), {total_filas} fila(s) revisadas.'))
