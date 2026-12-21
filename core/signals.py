"""Mantiene sincronizada la foto del esperado del arqueo.

Cualquier cambio en ventas, gastos o abonos de un turno recalcula el esperado
del arqueo si aún está abierto (borrador/declarado). Si el arqueo ya estaba
confirmado, marca `desincronizado` para que salte el aviso al revisarlo.

Antes, editar una venta (por ejemplo cambiar efectivo por transferencia)
no tocaba el arqueo y el admin veía un esperado distinto del real.
"""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import AbonoDeuda, Gasto, Venta


def _sync(sender, instance, **kwargs):
    # Import local para evitar ciclos (models.py no importa signals.py).
    from .arqueos import sincronizar_esperado
    sincronizar_esperado(getattr(instance, 'turno', None))


for _modelo in (Venta, Gasto, AbonoDeuda):
    post_save.connect(_sync, sender=_modelo, dispatch_uid=f'arqueo_sync_save_{_modelo.__name__}')
    post_delete.connect(_sync, sender=_modelo, dispatch_uid=f'arqueo_sync_delete_{_modelo.__name__}')
