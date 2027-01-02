# Receptor de respaldos — Donde Claudia (`dondeclau.pythonanywhere.com`)

Receptor mínimo de respaldos para el **Plan Gratuito de PythonAnywhere**. Solo recibe
envíos del ERP, guarda los archivos y expone estado/catálogo de solo lectura.

- **Dependencias:** biblioteca estándar de Python + Django (sin `requests`, `cryptography`, `celery`, admin ni estáticos).
- **Persistencia:** SQLite local (`data/backup.db`) solo para metadatos; los archivos viven en `data/` (`data/db/` y `data/catalogo.json`).
- **Sin tareas internas ni salida a internet:** el receptor no cifra, no descifra, no convierte el dump y no llama a ningún servicio externo. El dump del ERP se guarda tal cual llega (cifrado).
- La restauración real del dump MySQL se hace en el servidor del ERP; ver [Restauración](#restauración).

## Estructura

```text
backup-server/
├── manage.py
├── requirements.txt
├── restaurar.py                  # CLI de descifrado/verificación/restauración
├── backup_server/
│   ├── __init__.py
│   ├── settings.py
│   ├── urls.py
│   └── wsgi.py
├── respaldos/
│   ├── __init__.py
│   ├── apps.py
│   ├── models.py                 # SalvaRecibida, UltimoCatalogo
│   ├── views.py
│   ├── tests.py
│   └── migrations/0001_initial.py
└── README.md
```

## Endpoints

| Método | Ruta | Autenticación | Uso |
|---|---|---|---|
| `POST` | `/recibir/` | HMAC-SHA256 + timestamp (±300 s) | Recibe `db` o `catalogo` (multipart) |
| `GET` | `/health/` | Pública | Salud del receptor (`@never_cache`) |
| `GET` | `/catalogo/` | Pública | Último catálogo JSON (`Cache-Control: public, max-age=60`; 503 si no existe) |
| `GET` | `/estado/` | `X-Backup-Token` | Últimas 30 salvas + salud |
| `GET` | `/ultima/` | `X-Backup-Token` | Descarga el dump `db` más reciente (404 si no hay) |

### `POST /recibir/`

`multipart/form-data` con los campos:

- `tipo`: `db` o `catalogo`
- `ts`: epoch Unix en segundos (texto)
- `nombre`: nombre base seguro (sin `/`, `\`, `..`; solo `[A-Za-z0-9._-]`, empieza con alfanumérico, máx. 255)
- `firma`: hex de `HMAC-SHA256(BACKUP_SECRETO, f"{ts}|{tipo}|{sha256_hex(archivo)}")`
- `archivo`: contenido del archivo

Validaciones: `BACKUP_SECRETO` configurado, `abs(ahora - ts) <= 300`, firma con comparación en tiempo constante, `tipo` permitido, `nombre` seguro. Errores: JSON `{"ok": false, "error": "..."}` con `400` (timestamp/tipo/nombre/campos), `401` (firma) o `503` (servidor sin secreto).

- `tipo=db`: escribe atómicamente `BACKUP_DIR/db/<nombre>` (`.tmp` + `os.replace`), crea la fila `SalvaRecibida`, rota y responde:
  `{"ok": true, "tipo": "db", "sha256": "...", "retenidos": N}`
- `tipo=catalogo`: valida JSON UTF-8 objeto con lista `productos`, escribe atómicamente `BACKUP_DIR/catalogo.json`, actualiza `UltimoCatalogo` (fila única `pk=1`) y crea la fila `SalvaRecibida`; responde:
  `{"ok": true, "tipo": "catalogo", "sha256": "...", "catalogo_productos": N}`

`@csrf_exempt` está presente y justificado: es un endpoint máquina-a-máquina sin sesiones, cookies ni formularios; la autenticación es el HMAC por petición.

### `GET /health/`

Respuesta `200` siempre (si el método es `GET`):

```json
{
  "ok": true,
  "ultima_salva": "2027-01-02T12:00:00+00:00",
  "minutos_desde_ultima": 3,
  "estado": "al dia",
  "catalogo_actualizado": "2027-01-02T11:59:58+00:00",
  "catalogo_productos": 42
}
```

- `estado`: `"al dia"` si `minutos_desde_ultima <= 15`; `"atrasada"` si es mayor; `"sin salvas"` si no hay filas.
- `ultima_salva` considera cualquier fila de `SalvaRecibida` (dump `db` o `catalogo`).
- `catalogo_actualizado` / `catalogo_productos` son `null` hasta el primer catálogo.

### `GET /estado/` y `GET /ultima/`

Requieren `X-Backup-Token: sha256(BACKUP_SECRETO).hexdigest()` (SHA-256 en hex del secreto compartido); si falta o no coincide: `401` JSON.

`/estado/` responde:

```json
{
  "ok": true,
  "salvas": [
    {
      "id": 150,
      "tipo": "db",
      "nombre": "db-20270102-120000.sql.gz.enc",
      "tamano": 123456,
      "sha256": "…64 hex…",
      "recibida_en": "2027-01-02T12:00:00+00:00",
      "origen": "203.0.113.10"
    }
  ],
  "health": { "ok": true, "estado": "al dia", "…": "…" }
}
```

`salvas` trae como máximo las 30 filas más recientes. `/ultima/` devuelve el archivo `db` más reciente con `FileResponse` (`application/octet-stream`, `Content-Disposition: attachment`); `404` JSON si no hay ninguno o falta el archivo.

## Retención de dumps `db`

La rotación se ejecuta después de guardar cada `db`:

1. Hasta **144 archivos** de las últimas 24 h (cadencia de 10 min).
2. **1 por hora** para el resto de los últimos 7 días.
3. **1 por día** para los días 7 a 30.
4. Tope de **250 MiB** en `data/db/`: se eliminan los más antiguos hasta cumplirlo.
5. Tope duro de **144 archivos/registros `db`** en total (prioridad para los más recientes). Si un único archivo supera 250 MiB, también se elimina.

Las filas `SalvaRecibida` de un dump expirado se borran junto con su archivo. `data/db/` es administrado exclusivamente por el receptor: los archivos huérfanos o `.tmp` que no correspondan a una fila vigente se eliminan en la rotación. El catálogo (`catalogo.json`) no rota; se sobrescribe y sus filas `SalvaRecibida` se conservan.

## Pruebas locales

No requieren MySQL ni variables de entorno (cada test usa un `BACKUP_DIR` temporal y SQLite en memoria):

```bash
cd backup-server
py -3.13 manage.py test
# o: python manage.py test
```

Cubren: envío `db` válido, firma inválida (401), timestamp viejo (400), traversal de `nombre` (400), catálogo válido con `/catalogo/` y `/health/` `"al dia"`, salud `"atrasada"` a los 30 min, límite de 15 min, `/estado/` y `/ultima/` con/sin token, 404 de `/ultima/`, máximo 30 filas en `/estado/`, rotación a 144 archivos con 150 envíos y rotación por tamaño.

Probado con Python 3.13.7 y Django 6.0.3. `requirements.txt` acepta `Django>=4.2,<6.1`; el código no usa APIs exclusivas de una versión.

---

## Despliegue paso a paso en PythonAnywhere Free

> Valores usados abajo: usuario `dondeclau`, dominio `dondeclau.pythonanywhere.com`,
> proyecto en `/home/dondeclau/sistema-erp-donde-claudia/backup-server`. Si tu usuario o carpeta
> difieren, sustitúyelos en todos los comandos y en el WSGI.

### 1. Cuenta y consola Bash

1. Crea la cuenta gratuita `dondeclau` en <https://www.pythonanywhere.com> (si ya existe, inicia sesión).
2. Abre **Consoles → Bash** (se crea una consola nueva si no hay ninguna).
3. Verifica la versión de Python que usarás (idealmente 3.13; en la pestaña **Web** debe coincidir):

```bash
python3 --version
```

### 2. Subir el código

Opción A — clonar el repositorio (si PythonAnywhere puede acceder a él):

```bash
cd ~
git clone <URL_DEL_REPOSITORIO> sistema-erp-donde-claudia
cd ~/sistema-erp-donde-claudia/backup-server
```

Opción B — sin git: sube un ZIP de `backup-server/` con **Files → Upload a file** a
`/home/dondeclau/`, y descomprímelo:

```bash
cd ~
unzip backup-server.zip -d sistema-erp-donde-claudia
cd ~/sistema-erp-donde-claudia/backup-server
```

### 3. Instalar Django y migrar

Usa el mismo Python que elegirás en la Web (si `pip` no corresponde, usa
`python3.13 -m pip ...`):

```bash
pip install --user django
# Equivalente reproducible: pip install --user -r requirements.txt
python3 manage.py check
python3 manage.py migrate
```

Esto crea `data/backup.db`. La carpeta `data/` debe ser escribible por tu usuario
(lo es en tu home). No ejecutes `migrate` con MySQL: este proyecto siempre usa SQLite.

Genera secretos fuertes (guárdalos en un gestor de contraseñas):

```bash
python3 -c "import secrets; print('DJANGO_SECRET_KEY=' + secrets.token_urlsafe(50))"
python3 -c "import secrets; print('BACKUP_SECRETO=' + secrets.token_urlsafe(48))"
python3 -c "import secrets; print('BACKUP_KEY=' + secrets.token_urlsafe(32))"
```

- `BACKUP_SECRETO`: el **mismo** valor debe estar en el emisor del ERP (CPanel); si no coincide, `/recibir/` responde 401.
- `BACKUP_KEY`: el emisor cifra con esta frase; el receptor **no la necesita para recibir**, pero sin ella no se puede restaurar. Usa la misma que el emisor y resguárdala.
- `DJANGO_SECRET_KEY`: exclusiva de este receptor.

### 4. Crear la Web app (configuración manual)

1. Pestaña **Web → Add a new web app → Next**.
2. Elige **Manual configuration** (no el asistente Django) → **Python 3.13** (o la versión disponible que coincida con la de tu consola; Django 6 requiere 3.12+, Django 5.2 funciona en 3.10+).
3. **Source code:** `/home/dondeclau/sistema-erp-donde-claudia/backup-server`
4. **Working directory:** `/home/dondeclau/sistema-erp-donde-claudia/backup-server`
5. En la sección **Code**, abre el archivo WSGI (PythonAnywhere lo llama
   `/var/www/dondeclau_pythonanywhere_com_wsgi.py`) con el enlace **WSGI configuration file**
   y reemplaza todo su contenido por:

```python
import os
import sys

path = "/home/dondeclau/sistema-erp-donde-claudia/backup-server"
if path not in sys.path:
    sys.path.insert(0, path)

# Variables de entorno del proceso web. En PythonAnywhere gratuito se definen aquí,
# NO en la consola Bash (la consola no las hereda a la app web).
os.environ["DJANGO_SETTINGS_MODULE"] = "backup_server.settings"
os.environ["DJANGO_DEBUG"] = "0"
os.environ["DJANGO_SECRET_KEY"] = "PEGA_AQUI_TU_DJANGO_SECRET_KEY"
os.environ["BACKUP_SECRETO"] = "PEGA_AQUI_TU_BACKUP_SECRETO"
os.environ["BACKUP_KEY"] = "PEGA_AQUI_TU_BACKUP_KEY"  # opcional para recibir; necesaria para restaurar
os.environ["BACKUP_DIR"] = "/home/dondeclau/sistema-erp-donde-claudia/backup-server/data"

# settings.py lee las variables anteriores al importar la aplicación.
from backup_server.wsgi import application
```

6. Pulsa **Reload** (recarga la app). No hace falta configurar archivos estáticos ni
   "Force HTTPS" es opcional (recomendado).
7. Si algo falla, revisa **Web → Error log** (`/var/log/dondeclau.pythonanywhere.com.error.log`).

> `backup_server/wsgi.py` también sirve como entrada WSGI y documenta este mismo
> mecanismo; los secretos reales deben vivir solo en el WSGI de PythonAnywhere, nunca en el repositorio.

### 5. Verificar con `curl`

Desde tu equipo o desde la consola Bash de PythonAnywhere:

```bash
# Salud pública: 200 JSON. Antes del primer envío debe decir "sin salvas".
curl -i https://dondeclau.pythonanywhere.com/health/

# Catálogo público: 503 JSON hasta que el ERP envíe el primero; después 200 application/json.
curl -i https://dondeclau.pythonanywhere.com/catalogo/

# Sin token debe ser 401.
curl -i https://dondeclau.pythonanywhere.com/estado/

# Con token (misma fórmula que usa el receptor).
export BACKUP_SECRETO='TU_BACKUP_SECRETO'
TOKEN=$(python3 -c "import hashlib,os; print(hashlib.sha256(os.environ['BACKUP_SECRETO'].encode()).hexdigest())")
curl -sS -H "X-Backup-Token: $TOKEN" https://dondeclau.pythonanywhere.com/estado/ | python3 -m json.tool
curl -sS -OJ -H "X-Backup-Token: $TOKEN" https://dondeclau.pythonanywhere.com/ultima/
```

`/health/` debe pasar a `"estado": "al dia"` después de que el ERP envíe su primera salva
(el emisor envía catálogo y dump; el cron recomendado es cada 10 minutos). Si pasados
15 minutos no hay envíos, cambia a `"atrasada"`.

Prueba opcional de un envío firmado manual (Úsala solo con un archivo de prueba o un respaldo real;
el archivo quedará como última salva):

```bash
TS=$(date +%s)
NOMBRE="db-prueba.sql.gz.enc"
SHA=$(sha256sum "$NOMBRE" | cut -d' ' -f1)
FIRMA=$(printf '%s' "$TS|db|$SHA" | openssl dgst -sha256 -hmac "$BACKUP_SECRETO" -hex | awk '{print $NF}')
curl -sS -X POST https://dondeclau.pythonanywhere.com/recibir/ \
  -F "tipo=db" -F "ts=$TS" -F "nombre=$NOMBRE" -F "firma=$FIRMA" \
  -F "archivo=@$NOMBRE"
```

---

## Cron en CPanel (emisor del ERP)

El emisor del ERP (`manage.py enviar_salva`) debe ejecutarse cada 10 minutos y tener
`BACKUP_DESTINO=https://dondeclau.pythonanywhere.com`, el mismo `BACKUP_SECRETO` y la
misma `BACKUP_KEY` que el receptor.

En CPanel → **Cron Jobs** → **Add New Cron Job**, usa la expresión:

```cron
*/10 * * * * /home/USUARIO/bin/enviar_salva.sh >> /home/USUARIO/logs/enviar_salva.log 2>&1
```

Creación recomendada del wrapper (evita poner secretos en la línea del cron):

```bash
mkdir -p ~/bin ~/logs
cat > ~/bin/enviar_salva.sh <<'SH'
#!/bin/bash
export BACKUP_DESTINO="https://dondeclau.pythonanywhere.com"
export BACKUP_SECRETO="TU_BACKUP_SECRETO"
export BACKUP_KEY="TU_BACKUP_KEY"
cd /home/USUARIO/system_erp || exit 1
exec /home/USUARIO/virtualenv/system_erp/3.11/bin/python manage.py enviar_salva
SH
chmod 700 ~/bin/enviar_salva.sh
```

Sustituye `USUARIO`, `/home/USUARIO/system_erp`, la ruta de la virtualenv y la versión
de Python (`3.11`) por las reales de tu CPanel. Si prefieres una línea sin wrapper:

```cron
*/10 * * * * cd /home/USUARIO/system_erp && BACKUP_DESTINO=https://dondeclau.pythonanywhere.com BACKUP_SECRETO='...' BACKUP_KEY='...' /home/USUARIO/virtualenv/system_erp/3.11/bin/python manage.py enviar_salva >> /home/USUARIO/logs/enviar_salva.log 2>&1
```

Comprueba el log (`~/logs/enviar_salva.log`) y luego `/health/`: debe aparecer `"al dia"`
y `catalogo_productos` con el número de productos.

---

## Restauración

> **Honestidad ante todo:** el dump del ERP es un volcado **MySQL** (`mysqldump`),
> comprimido con gzip y cifrado con OpenSSL. El receptor guarda metadatos en SQLite y
> el archivo cifrado; **no convierte MySQL a SQLite ni carga el dump en SQLite**.
> La restauración real se hace en MySQL/MariaDB (CPanel). `restaurar.py` descifra,
> descomprime, verifica y muestra el comando exacto de restauración.

### 1. Obtener el respaldo

Desde PythonAnywhere (Files) el último dump está en
`/home/dondeclau/sistema-erp-donde-claudia/backup-server/data/db/`, o descárgalo por HTTP:

```bash
export BACKUP_SECRETO='TU_BACKUP_SECRETO'
TOKEN=$(python3 -c "import hashlib,os; print(hashlib.sha256(os.environ['BACKUP_SECRETO'].encode()).hexdigest())")
curl -sS -H "X-Backup-Token: $TOKEN" https://dondeclau.pythonanywhere.com/estado/ | python3 -m json.tool
curl -sS -OJ -H "X-Backup-Token: $TOKEN" https://dondeclau.pythonanywhere.com/ultima/
sha256sum db-*.sql.gz.enc   # debe coincidir con el sha256 de /estado/
```

### 2. Descifrar y descomprimir a `.sql`

En PythonAnywhere (consola Bash) o en tu equipo, con la misma `BACKUP_KEY` del emisor:

```bash
export BACKUP_KEY='TU_BACKUP_KEY'
python3 restaurar.py db-20270102-120000.sql.gz.enc -o dump.sql
```

- Si el archivo termina en `.enc`, usa `openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_KEY` (la clave nunca va en `argv`).
- Verifica gzip (CRC) y escribe `dump.sql` solo si todo es válido.
- Imprime `-- Totalidad de tablas: N` (parseado de las líneas `CREATE TABLE`) y las instrucciones.
- Si el archivo es un respaldo de desarrollo generado desde SQLite (cabecera `SQLite format 3`),
  lo detecta, lo guarda como `.sqlite` y avisa que **no** es SQL de MySQL.

### 3. Restaurar en MySQL (CPanel)

El dump no incluye `CREATE DATABASE` ni `USE`; selecciona una base existente. Haz antes
un respaldo de la base actual y, si es posible, pon el ERP en mantenimiento:

```bash
mysql -u USUARIO -p NOMBRE_BD < dump.sql
```

- `USUARIO`, `NOMBRE_BD` y `dump.sql` se sustituyen por los de CPanel y la ruta real del archivo.
- Alternativa: **phpMyAdmin → selecciona la base → Importar → elige `dump.sql` → Continuar**.
- El dump trae `DROP TABLE IF EXISTS` para las tablas que incluye: la restauración reemplaza esas tablas.
- Al terminar, entra al ERP, revisa ventas/productos/inventarios y el log de la aplicación.

### 4. Modo `--verificar` (sin dejar el `.sql`)

```bash
python3 restaurar.py db-20270102-120000.sql.gz.enc --verificar
```

Verifica descifrado OpenSSL, integridad gzip y cuenta tablas (`-- Totalidad de tablas: N`).
El `.sql` se escribe en un archivo temporal que se elimina al terminar (salvo que pases `--salida`).
Con `--verificar --salida dump.sql` se conserva el `.sql`.

### 5. Drill de fixture JSON en SQLite temporal (opcional)

```bash
python3 restaurar.py --verificar --fixture respaldos-fixture.json
# También se puede validar el archivo y el fixture en la misma corrida:
python3 restaurar.py db-20270102-120000.sql.gz.enc --verificar --fixture respaldos-fixture.json
```

- Crea una SQLite **temporal**, ejecuta `migrate`, carga el fixture con `loaddata`, imprime
  cuántas filas quedaron y elimina la base temporal. No toca `data/backup.db` ni requiere MySQL.
- El fixture debe usar modelos instalados en **este** proyecto (`respaldos.salvarecibida`,
  `respaldos.ultimocatalogo`). Es un simulacro del mecanismo Django de restauración, no una
  conversión del dump MySQL del ERP: un fixture con modelos `core.*` del ERP no se puede cargar aquí.
- Ejemplo de fixture válido:

```json
[
  {
    "model": "respaldos.salvarecibida",
    "pk": 1,
    "fields": {
      "tipo": "db",
      "nombre": "db-20270102-120000.sql.gz.enc",
      "tamano": 123456,
      "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "recibida_en": "2027-01-02T12:00:00Z",
      "origen": "prueba"
    }
  }
]
```

> No existe conversión MySQL→SQLite en este proyecto, y `--verificar` no pretende
> restaurar el ERP en SQLite. La restauración real es el paso 3 en MySQL.

## Seguridad y operación

- Todo el tráfico va por HTTPS (`https://dondeclau.pythonanywhere.com`). No uses `http://` para enviar secretos.
- `BACKUP_SECRETO` y `BACKUP_KEY` son independientes: el primero autentica envíos; la segunda cifra el dump. Guarda `BACKUP_KEY` fuera del receptor (gestor de contraseñas): sin ella los respaldos son irrecuperables.
- Rota secretos cambiando ambos lados (emisor WSGI/cron y receptor WSGI) y recuerda que los respaldos antiguos siguen necesitando la `BACKUP_KEY` con la que se cifraron.
- Ante `401` en `/recibir/`: revisa que `BACKUP_SECRETO` sea idéntico en emisor y receptor, y que el reloj de ambos servidores esté sincronizado (ventana ±300 s).
- Ante `503` en `/recibir/`: falta `BACKUP_SECRETO` en el WSGI del receptor.
- Ante `/health/` con `"atrasada"` o `"sin salvas"`: revisa el cron de CPanel y `~/logs/enviar_salva.log`.
- PythonAnywhere Free tiene disco limitado; por eso la rotación mantiene como máximo 144 dumps y 250 MiB en `data/db/`. No borres `data/backup.db` ni la carpeta `data/` mientras la app esté corriendo.
- No hay `admin` ni vistas de escritura pública: el único POST es `/recibir/` y está firmado.
