"""Configuración mínima del receptor de respaldos para PythonAnywhere Free.

Solo usa SQLite (metadatos) y el sistema de archivos (archivos de respaldo).
No hay tareas programadas, ni admin, ni archivos estáticos, ni salida a internet.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _env_bool(nombre, default=False):
    valor = os.environ.get(nombre)
    if valor is None:
        return default
    return valor.strip().lower() in {"1", "true", "yes", "on", "si", "sí"}


# Clave interna de Django. En producción debe venir de DJANGO_SECRET_KEY.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or (
    "dev-inseguro-solo-para-pruebas-locales-cambiar-en-produccion"
)

# DJANGO_DEBUG es el nombre recomendado; se acepta DEBUG como alias.
DEBUG = _env_bool("DJANGO_DEBUG", _env_bool("DEBUG", False))

ALLOWED_HOSTS = [
    "dondeclau.pythonanywhere.com",
    "localhost",
    "127.0.0.1",
]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "respaldos",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "backup_server.urls"
TEMPLATES = []
WSGI_APPLICATION = "backup_server.wsgi.application"

# Base SQLite local del receptor: solo metadatos (SalvaRecibida / UltimoCatalogo).
# No contiene los datos del ERP; el dump cifrado se guarda como archivo opaco.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "backup.db",
        "OPTIONS": {"timeout": 20},
    }
}

AUTH_PASSWORD_VALIDATORS = []
LANGUAGE_CODE = "es"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Secretos del protocolo de respaldo. Se leen del entorno en tiempo de ejecución.
# En PythonAnywhere se definen en el archivo WSGI generado (ver README.md).
BACKUP_SECRETO = os.environ.get("BACKUP_SECRETO", "")
BACKUP_KEY = os.environ.get("BACKUP_KEY", "")
# Directorio de archivos de respaldo; por defecto <proyecto>/data.
BACKUP_DIR = (
    Path(os.environ["BACKUP_DIR"]).expanduser()
    if os.environ.get("BACKUP_DIR")
    else DATA_DIR
)
