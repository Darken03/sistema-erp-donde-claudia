"""Rellena las «fotos» de nombre de los registros históricos.

Se usa cuando la migración 0035 se marcó como aplicada con --fake (porque
las columnas ya existían de un intento anterior fallido) y hace falta
poblar los campos *_nombre desde los usuarios actuales.
"""
from django.core.management.base import BaseCommand

from core.models import (
    AbonoDeuda, Deuda, Gasto, RetiroDonacion, Turno, Venta,
)


def nombre(user):
    if not user:
        return ''
    completo = ' '.join(
        p for p in (user.first_name, user.last_name) if p).strip()
    return completo or user.username or ''


class Command(BaseCommand):
    help = 'Backfill de campos *_nombre para registros históricos.'

    def handle(self, *args, **opts):
        total = 0
        pares = [
            (Venta.objects.filter(cajero__isnull=False), 'cajero',
             'cajero_nombre', ('cajero',)),
            (Gasto.objects.filter(cajero__isnull=False), 'cajero',
             'cajero_nombre', ('cajero',)),
            (Deuda.objects.filter(registrada_por__isnull=False),
             'registrada_por', 'registrada_por_nombre', ('registrada_por',)),
            (AbonoDeuda.objects.filter(registrada_por__isnull=False),
             'registrada_por', 'registrada_por_nombre', ('registrada_por',)),
            (RetiroDonacion.objects.filter(beneficiario__isnull=False),
             'beneficiario', 'beneficiario_nombre', ('beneficiario',)),
            (RetiroDonacion.objects.filter(registrado_por__isnull=False),
             'registrado_por', 'registrado_por_nombre', ('registrado_por',)),
        ]
        for qs, fk, campo, select in pares:
            lote = []
            for fila in qs.select_related(*select).iterator():
                setattr(fila, campo, nombre(getattr(fila, fk)))
                lote.append(fila)
                if len(lote) >= 500:
                    qs.model.objects.bulk_update(lote, [campo], batch_size=500)
                    total += len(lote)
                    lote = []
            if lote:
                qs.model.objects.bulk_update(lote, [campo], batch_size=500)
                total += len(lote)

        lote = []
        for turno in Turno.objects.filter(empleado__isnull=False).select_related(
                'empleado__user').iterator():
            turno.empleado_nombre = nombre(turno.empleado.user)
            lote.append(turno)
            if len(lote) >= 500:
                Turno.objects.bulk_update(lote, ['empleado_nombre'], batch_size=500)
                total += len(lote)
                lote = []
        if lote:
            Turno.objects.bulk_update(lote, ['empleado_nombre'], batch_size=500)
            total += len(lote)

        self.stdout.write(self.style.SUCCESS(
            f'Nombres actualizados en {total} registro(s).'))
