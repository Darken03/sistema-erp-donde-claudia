from django.db import models


class SalvaRecibida(models.Model):
    """Registro de cada archivo recibido (dump de BD o catálogo JSON)."""

    TIPO_DB = "db"
    TIPO_CATALOGO = "catalogo"
    TIPO_CHOICES = [
        (TIPO_DB, "Base de datos"),
        (TIPO_CATALOGO, "Catálogo"),
    ]

    tipo = models.CharField(max_length=16, choices=TIPO_CHOICES, db_index=True)
    nombre = models.CharField(max_length=255)
    tamano = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)
    recibida_en = models.DateTimeField(auto_now_add=True, db_index=True)
    origen = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["-recibida_en", "-id"]
        indexes = [
            models.Index(
                fields=["tipo", "recibida_en"],
                name="salva_tipo_fecha_idx",
            ),
        ]

    def __str__(self):
        return f"{self.tipo}:{self.nombre} ({self.recibida_en:%Y-%m-%d %H:%M:%S})"


class UltimoCatalogo(models.Model):
    """Metadatos del último catálogo aplicado (fila única, pk=1)."""

    actualizado_en = models.DateTimeField()
    version = models.CharField(max_length=64, blank=True, default="")
    productos = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        verbose_name = "último catálogo"
        verbose_name_plural = "último catálogo"

    def save(self, *args, **kwargs):
        # Garantiza el patrón singleton: siempre se actualiza la misma fila.
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Catálogo ({self.productos} productos, {self.actualizado_en:%Y-%m-%d %H:%M:%S})"
