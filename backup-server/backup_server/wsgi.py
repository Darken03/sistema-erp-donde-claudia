"""Entrada WSGI para PythonAnywhere.

En PythonAnywhere NO se debe exponer este archivo directamente si los secretos
no están en el entorno. El archivo WSGI que genera PythonAnywhere
(/var/www/dondeclau_pythonanywhere_com_wsgi.py) debe:

  1. Agregar la carpeta del proyecto a sys.path:
         sys.path.insert(0, "/home/dondeclau/sistema-erp-donde-claudia/backup-server")
  2. Definir las variables de entorno ANTES de importar este módulo:
         os.environ["DJANGO_SECRET_KEY"] = "..."   # clave interna de Django
         os.environ["BACKUP_SECRETO"] = "..."       # secreto HMAC compartido con el ERP
         os.environ["BACKUP_KEY"] = "..."           # frase para openssl (solo restaurar)
         os.environ["BACKUP_DIR"] = "/home/dondeclau/sistema-erp-donde-claudia/backup-server/data"
         os.environ["DJANGO_DEBUG"] = "0"
  3. Importar la aplicación:
         from backup_server.wsgi import application

Los valores reales viven solo en ese archivo WSGI (fuera del repositorio) o en
el entorno del proceso. No escribas secretos reales en este archivo.
"""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backup_server.settings")

# get_wsgi_application() lee settings, y settings lee los secretos de os.environ.
application = get_wsgi_application()
