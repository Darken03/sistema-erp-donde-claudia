"""Genera/actualiza el registro diario de ganancias y bonos.

En el servidor (ideal diario por cron):

    python manage.py actualizar_ganancias              # hoy
    python manage.py actualizar_ganancias --dias 30    # últimos 30 días
    python manage.py actualizar_ganancias --fecha 2026-12-20
"""
from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.ganancias import calcular_dia, calcular_rango


class Command(BaseCommand):
    help = 'Actualiza GananciaDiaria y BonoCajeraDiario.'

    def add_arguments(self, parser):
        parser.add_argument('--fecha', help='YYYY-MM-DD (por defecto hoy)')
        parser.add_argument('--dias', type=int, default=1,
                            help='Cantidad de días hacia atrás a recalcular.')

    def handle(self, *args, **opts):
        try:
            hasta = (date.fromisoformat(opts['fecha']) if opts['fecha']
                     else timezone.localdate())
        except ValueError:
            self.stderr.write('Fecha inválida; use YYYY-MM-DD.')
            return
        dias = max(1, opts['dias'])
        desde = hasta - timedelta(days=dias - 1)
        resultados = calcular_rango(desde, hasta, aplicar=True)
        total_bonos = sum((r['bono_total'] for r in resultados))
        self.stdout.write(self.style.SUCCESS(
            f'Actualizados {len(resultados)} dia(s) ({desde} -> {hasta}). '
            f'Bonos: ${total_bonos}.'))
        for r in resultados:
            self.stdout.write(
                f"  {r['fecha']}: ventas=${r['total_ventas']} "
                f"neta=${r['ganancia_neta']} bono=${r['bono_total']}")
