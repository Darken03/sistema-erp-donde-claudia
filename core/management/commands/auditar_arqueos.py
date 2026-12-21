"""Audita día por día si el esperado guardado en cada arqueo coincide
con las ventas/gastos/abonos actuales del turno.

En el servidor:

    python manage.py auditar_arqueos
    python manage.py auditar_arqueos --desde 2026-12-01 --hasta 2026-12-20
    python manage.py auditar_arqueos --solo-transferencia

`diferencia = esperado guardado - esperado real`. Si es distinta de cero,
el turno cambió después de declarar (edición de método de pago, venta
posterior, gasto/abono añadido, etc.).
"""
from collections import defaultdict
from decimal import Decimal as D

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.arqueos import CAMPOS_ESPERADO, diferencias_arqueo, valores_esperado
from core.models import Turno

ETIQUETAS = {
    'esperado_efectivo': 'Efectivo',
    'esperado_transferencia': 'Transferencia',
    'esperado_deudas': 'Deudas',
    'esperado_deudas_efectivo': 'Deudas ef.',
    'esperado_deudas_transferencia': 'Deudas tr.',
}


class Command(BaseCommand):
    help = 'Detecta arqueos cuyo esperado guardado difiere del esperado real del turno.'

    def add_arguments(self, parser):
        parser.add_argument('--desde', help='Fecha inicial YYYY-MM-DD')
        parser.add_argument('--hasta', help='Fecha final YYYY-MM-DD')
        parser.add_argument(
            '--solo-transferencia', action='store_true',
            help='Mostrar solo turnos con diferencia en la transferencia esperada.')

    def handle(self, *args, **opts):
        turnos = Turno.objects.select_related('empleado__user').prefetch_related(
            'arqueo').order_by('fecha_apertura')
        desde = opts.get('desde')
        hasta = opts.get('hasta')
        if desde:
            turnos = turnos.filter(fecha_apertura__date__gte=desde)
        if hasta:
            turnos = turnos.filter(fecha_apertura__date__lte=hasta)

        por_dia = defaultdict(list)
        total_turnos = 0
        for turno in turnos:
            arqueo = getattr(turno, 'arqueo', None)
            if arqueo is None:
                continue
            total_turnos += 1
            diffs = diferencias_arqueo(turno)
            if opts['solo_transferencia']:
                if not diffs.get('esperado_transferencia'):
                    continue
            elif not any(diffs.values()):
                continue
            real = valores_esperado(turno)
            dia = timezone.localtime(turno.fecha_apertura).date().isoformat()
            por_dia[dia].append((turno, arqueo, diffs, real))

        self.stdout.write(
            f'Turnos con arqueo revisados: {total_turnos}. '
            f'Días con diferencias: {len(por_dia)}')
        for dia in sorted(por_dia):
            self.stdout.write(self.style.WARNING(f'\n=== {dia} ==='))
            for turno, arqueo, diffs, real in por_dia[dia]:
                estado = 'cerrado' if not turno.abierto else 'ABIERTO'
                self.stdout.write(
                    f'  Turno #{turno.pk} · {turno.empleado_display} · '
                    f'arqueo {arqueo.estado} · {estado}')
                for campo in CAMPOS_ESPERADO:
                    d = diffs.get(campo) or D('0')
                    if not d:
                        continue
                    self.stdout.write(
                        f'    {ETIQUETAS[campo]:>18}: guardado={getattr(arqueo, campo)} '
                        f'real={real[campo]} diferencia={d}')

        if not por_dia:
            self.stdout.write(self.style.SUCCESS('\nSin diferencias en el periodo.'))
