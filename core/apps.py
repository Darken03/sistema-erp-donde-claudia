from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        # Sincroniza el esperado del arqueo cuando cambian ventas/gastos/abonos.
        from . import signals  # noqa: F401
