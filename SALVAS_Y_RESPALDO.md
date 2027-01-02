# Salvas cada 10 min + respaldo de solo lectura

Arquitectura acordada (PythonAnywhere **Free** + CPanel):

- **CPanel (`dondeclau.algomio.com`)** empuja cada **10 minutos** un dump MySQL
  comprimido y **cifrado AES-256**, firmado con HMAC-SHA256, más un snapshot
  JSON del catálogo (productos, categorías y deudores).
- **`dondeclau.pythonanywhere.com`** recibe y guarda (SQLite local), rota
  copias (144 recientes / horarias 7 días / diarias 30 días, máx. 250 MiB) y
  expone **solo lectura**: `/health/` y `/catalogo/`. **Nunca recibe ventas.**
- **APK BizMaster ERP 1.5**: si el principal no responde, `ping()` devuelve
  `BACKUP` → la app muestra *«Principal caído · respaldo en solo lectura»*,
  actualiza catálogo/precios desde `/catalogo/` y **mantiene las ventas en la
  cola offline** con `offline_id`; al volver el principal sincroniza todo sin
  duplicados ni divergencia de stock.

## Puesta en marcha (resumen)

Guía detallada del receptor: [`backup-server/README.md`](backup-server/README.md).

1. **PythonAnywhere Free**: crea la Web app `dondeclau.pythonanywhere.com`,
   sube la carpeta `backup-server/`, `pip install -r requirements.txt`,
   `python manage.py migrate`, y configura en el WSGI:
   `DJANGO_SECRET_KEY`, `BACKUP_SECRETO` (mismo que en CPanel) y `BACKUP_DIR`.
2. **CPanel**: crea `.env_salvas` (`chmod 600`) con `BACKUP_DESTINO`,
   `BACKUP_SECRETO`, `BACKUP_KEY`, credenciales DB y `DB_ENGINE=...mysql`.
   Instala el cron:
   ```cron
   */10 * * * * /home/algomio/public_html/dondeclau.algomio.com/scripts/cron_salva.sh
   ```
3. **APK 1.5** (`BizMasterERP-APK`): instalar en las tablets (misma firma →
   actualiza encima sin perder sesión).

## Verificación rápida

```bash
curl https://dondeclau.pythonanywhere.com/health/     # "estado": "al dia"
curl https://dondeclau.pythonanywhere.com/catalogo/   # JSON con productos/deudores
python backup-server/restaurar.py --verificar <dump.enc>   # openssl + gzip + tablas
```

## Seguridad

- `BACKUP_SECRETO` y `BACKUP_KEY` **nunca** se commitean ni se ponen en la URL;
  van en variables de entorno (`.env_salvas` con permiso 600 y WSGI de PA).
- El dump viaja **cifrado**; PythonAnywhere no sabe descifrarlo (solo guarda).
- `/estado/` y `/ultima/` exigen `X-Backup-Token = sha256(BACKUP_SECRETO)`.
- Si `/health/` pasa 15 min sin salvas, el sistema marca `atrasada`: revisa
  `logs/salva.log` en CPanel.
