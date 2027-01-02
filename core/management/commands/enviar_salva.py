"""Envía salvas al servidor secundario: catálogo JSON + dump cifrado de la BD.

Uso típico (cron / Programador de tareas cada 10 minutos):

    python manage.py enviar_salva
    python manage.py enviar_salva --destino https://dondeclau.pythonanywhere.com
    python manage.py enviar_salva --solo-catalogo
    python manage.py enviar_salva --sin-cifrar

Variables de entorno obligatorias:
    BACKUP_DESTINO  URL base del receptor (ej. https://dondeclau.pythonanywhere.com)
    BACKUP_SECRETO  secreto compartido para la firma HMAC-SHA256
    BACKUP_KEY      contraseña para cifrar el dump con OpenSSL AES-256

El receptor expone POST <BACKUP_DESTINO>/recibir/ y recibe multipart/form-data
con los campos: tipo ('catalogo' | 'db'), ts, nombre, firma y archivo.
firma = HMAC-SHA256(BACKUP_SECRETO, "ts|tipo|sha256_hex(archivo)").
"""
import gzip
import hashlib
import hmac
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


TIMEOUT_POST = 90
MAX_PRODUCTOS = 2000
MAX_DEUDORES = 30
NOMBRE_CATALOGO = 'catalogo.json'

PISTA_MYSQLDUMP = (
    'Instala el cliente de MySQL/MariaDB (paquete mysql-client o '
    'mariadb-client) o agrega su carpeta bin al PATH.'
)
PISTA_OPENSSL = (
    'Instala OpenSSL (paquete openssl) o agrega su carpeta bin al PATH.'
)


def _ahora_local():
    ahora = timezone.now()
    if timezone.is_aware(ahora):
        ahora = timezone.localtime(ahora)
    return ahora


def _iso_local_ahora():
    return _ahora_local().isoformat()


def _texto_corto(valor, limite=300):
    """Normaliza bytes/str a una línea corta y segura para mensajes de error."""
    if valor is None:
        return ''
    if isinstance(valor, (bytes, bytearray)):
        valor = bytes(valor).decode('utf-8', errors='replace')
    else:
        valor = str(valor)
    return ' '.join(valor.split())[:limite]


# ---------------------------------------------------------------------------
# Catálogo (solo lectura, mismo formato que /pos/catalogo/ y /pos/deudores/)
# ---------------------------------------------------------------------------
def construir_catalogo():
    """Devuelve el dict JSON que se envía al servidor secundario."""
    from core.models import Categoria, Deudor, Producto
    from core.views import _serializar_producto_pos, saldo_deudor

    productos_qs = (
        Producto.objects.filter(activo=True, visible_pos=True, stock__gt=0)
        .select_related('categoria')
        .prefetch_related('presentaciones')
        .order_by('nombre')[:MAX_PRODUCTOS]
    )
    productos = [_serializar_producto_pos(p) for p in productos_qs]

    categorias = list(
        Categoria.objects.filter(
            productos__activo=True,
            productos__visible_pos=True,
            productos__stock__gt=0,
        )
        .distinct()
        .order_by('nombre')
        .values('id', 'nombre')
    )

    deudores = []
    deudores_qs = (
        Deudor.objects.filter(activo=True)
        .prefetch_related('deudas__abonos')
        .order_by('nombre', 'apellido')[:MAX_DEUDORES]
    )
    for d in deudores_qs:
        deudores.append({
            'id': d.id,
            'nombre': d.nombre,
            'apellido': d.apellido,
            'alias': d.alias,
            'nombre_display': d.nombre_display,
            'saldo': str(saldo_deudor(d)),
        })

    return {
        'productos': productos,
        'categorias': categorias,
        'deudores': deudores,
        'actualizado': _iso_local_ahora(),
    }


def _bytes_catalogo(catalogo):
    return json.dumps(catalogo, ensure_ascii=False).encode('utf-8')


# ---------------------------------------------------------------------------
# Dump de la base de datos (MySQL en producción, SQLite en local/dev)
# ---------------------------------------------------------------------------
def _ejecutar(cmd, *, nombre_bin, pista, env=None, input_bytes=None):
    kwargs = {
        'stdout': subprocess.PIPE,
        'stderr': subprocess.PIPE,
        'env': env,
        'check': False,
    }
    if input_bytes is not None:
        kwargs['input'] = input_bytes
    try:
        return subprocess.run(cmd, **kwargs)
    except FileNotFoundError:
        raise CommandError(
            f"No se encontró '{nombre_bin}' en PATH. {pista}")
    except OSError as exc:
        raise CommandError(f'No se pudo ejecutar {nombre_bin}: {exc}')


def _dump_mysql(db):
    name = str(db.get('NAME') or '').strip()
    if not name:
        raise CommandError('La base de datos MySQL no tiene NAME configurado.')

    cmd = ['mysqldump', '--single-transaction', '--quick', '--routines', '--triggers']
    user = db.get('USER')
    if user:
        cmd += ['-u', str(user)]
    host = db.get('HOST')
    if host:
        cmd += ['-h', str(host)]
    cmd.append(name)

    env = os.environ.copy()
    env.pop('BACKUP_SECRETO', None)
    env.pop('BACKUP_KEY', None)
    password = db.get('PASSWORD')
    if password:
        # Nunca en argv: mysqldump lee MYSQL_PWD del entorno.
        env['MYSQL_PWD'] = str(password)

    proc = _ejecutar(cmd, nombre_bin='mysqldump', pista=PISTA_MYSQLDUMP, env=env)
    if proc.returncode != 0:
        detalle = _texto_corto(getattr(proc, 'stderr', b'')) or 'sin detalle'
        raise CommandError(
            f'mysqldump falló (código {proc.returncode}): {detalle}')

    datos = proc.stdout or b''
    if isinstance(datos, str):
        datos = datos.encode('utf-8')
    return bytes(datos)


def _dump_sqlite(db):
    name = str(db.get('NAME') or '').strip()
    ruta = None
    if name and name != ':memory:' and not name.startswith('file:'):
        p = Path(name)
        if not p.is_absolute():
            p = Path(settings.BASE_DIR) / p
        if p.exists():
            ruta = p

    if ruta is not None:
        try:
            return ruta.read_bytes()
        except OSError as exc:
            raise CommandError(
                f'No se pudo leer la base SQLite {ruta}: {exc}')

    # BD en memoria (tests) o ruta no disponible como archivo: volcado lógico.
    try:
        from django.db import connection as django_conn
        django_conn.ensure_connection()
        sql = '\n'.join(django_conn.connection.iterdump())
        return sql.encode('utf-8')
    except Exception as exc:
        raise CommandError(f'No se pudo volcar la base SQLite: {exc}')


def _cifrar_openssl(datos, key):
    cmd = [
        'openssl', 'enc', '-aes-256-cbc', '-pbkdf2', '-salt',
        '-pass', 'env:BACKUP_KEY',
    ]
    env = os.environ.copy()
    env.pop('BACKUP_SECRETO', None)
    env.pop('MYSQL_PWD', None)
    env['BACKUP_KEY'] = key
    proc = _ejecutar(
        cmd, nombre_bin='openssl', pista=PISTA_OPENSSL,
        env=env, input_bytes=datos,
    )
    if proc.returncode != 0:
        detalle = _texto_corto(getattr(proc, 'stderr', b'')) or 'sin detalle'
        raise CommandError(
            f'openssl falló (código {proc.returncode}): {detalle}')
    salida = proc.stdout or b''
    if isinstance(salida, str):
        salida = salida.encode('utf-8')
    return bytes(salida)


def _construir_payload_db(key, sin_cifrar):
    db = settings.DATABASES['default']
    engine = str(db.get('ENGINE') or '').strip()
    stamp = _ahora_local().strftime('%Y%m%d-%H%M%S')

    if engine == 'django.db.backends.sqlite3' or engine.endswith('.sqlite3'):
        crudo = _dump_sqlite(db)
        base = f'db-sqlite-{stamp}'
    elif 'mysql' in engine or 'mariadb' in engine:
        crudo = _dump_mysql(db)
        base = f'db-{stamp}'
    else:
        raise CommandError(
            f'Motor de base de datos no soportado para la salva: {engine!r}')

    comprimido = gzip.compress(crudo)
    if sin_cifrar:
        return base + '.sql.gz', comprimido
    return base + '.sql.gz.enc', _cifrar_openssl(comprimido, key)


# ---------------------------------------------------------------------------
# Envío HTTP multipart + firma HMAC
# ---------------------------------------------------------------------------
def construir_multipart(campos, nombre_archivo, archivo_bytes):
    """Arma un cuerpo multipart/form-data con stdlib (sin dependencias)."""
    boundary = uuid.uuid4().hex
    partes = []
    for nombre, valor in campos:
        partes.append(
            (
                f'--{boundary}\r\n'
                f'Content-Disposition: form-data; name="{nombre}"\r\n\r\n'
                f'{valor}\r\n'
            ).encode('utf-8')
        )
    partes.append(
        (
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="archivo"; '
            f'filename="{nombre_archivo}"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n'
        ).encode('utf-8')
    )
    partes.append(archivo_bytes)
    partes.append(f'\r\n--{boundary}--\r\n'.encode('utf-8'))
    cuerpo = b''.join(partes)
    content_type = f'multipart/form-data; boundary={boundary}'
    return cuerpo, content_type


def _firma_payload(secreto, ts, tipo, sha):
    mensaje = f'{ts}|{tipo}|{sha}'.encode('utf-8')
    return hmac.new(
        secreto.encode('utf-8'), mensaje, hashlib.sha256).hexdigest()


def _resumen_respuesta(data):
    claves = ('ok', 'mensaje', 'archivo', 'guardado', 'bytes', 'error')
    resumen = {k: data[k] for k in claves if k in data}
    if not resumen:
        resumen = data
    return json.dumps(resumen, ensure_ascii=False, default=str)[:160]


def _leer_error_http(exc):
    texto = ''
    try:
        cuerpo = exc.read()
        if isinstance(cuerpo, bytes):
            cuerpo = cuerpo.decode('utf-8', errors='replace')
        texto = str(cuerpo or '')
        try:
            data = json.loads(texto)
            if isinstance(data, dict) and data.get('error'):
                texto = str(data['error'])
        except (ValueError, TypeError):
            pass
    except Exception:
        texto = str(getattr(exc, 'reason', '') or exc)
    return (_texto_corto(texto) or 'sin detalle')[:200]


def _status_de(resp):
    status = getattr(resp, 'status', None)
    if not isinstance(status, int):
        status = getattr(resp, 'code', None)
    if not isinstance(status, int):
        status = 200
    return status


def _leer_respuesta(resp):
    """Devuelve (status, cuerpo) funcionando con HTTPResponse real o mocks."""
    status = _status_de(resp)
    cuerpo = None
    try:
        cuerpo = resp.read()
    except Exception:
        cuerpo = None
    if not isinstance(cuerpo, (bytes, bytearray, str)):
        # Compatibilidad con mocks configurados vía __enter__ (context manager).
        if hasattr(resp, '__enter__'):
            with resp as ctx:
                cuerpo = ctx.read()
                status_ctx = getattr(ctx, 'status', None)
                if isinstance(status_ctx, int):
                    status = status_ctx
                else:
                    code_ctx = getattr(ctx, 'code', None)
                    if isinstance(code_ctx, int):
                        status = code_ctx
        else:
            if cuerpo is None:
                cuerpo = b''
    else:
        cerrar = getattr(resp, 'close', None)
        if callable(cerrar):
            cerrar()
    return status, cuerpo


def _post_payload(destino, tipo, nombre, payload_bytes, secreto):
    """Firma y envía un archivo al receptor. Devuelve metadatos del envío."""
    ts = str(int(time.time()))
    sha = hashlib.sha256(payload_bytes).hexdigest()
    firma = _firma_payload(secreto, ts, tipo, sha)

    body, content_type = construir_multipart(
        [('tipo', tipo), ('ts', ts), ('nombre', nombre), ('firma', firma)],
        nombre, payload_bytes,
    )
    url = destino.rstrip('/') + '/recibir/'
    req = urllib.request.Request(
        url,
        data=body,
        method='POST',
        headers={
            'Content-Type': content_type,
            'Content-Length': str(len(body)),
            'User-Agent': 'BizzMasterERP-enviar-salva/1.0',
        },
    )

    try:
        resp = urllib.request.urlopen(req, timeout=TIMEOUT_POST)
    except urllib.error.HTTPError as exc:
        detalle = _leer_error_http(exc)
        raise CommandError(
            f'El servidor de respaldo rechazó {tipo} '
            f'(HTTP {exc.code}): {detalle}')
    except urllib.error.URLError as exc:
        raise CommandError(
            f'No se pudo conectar con {url}: {_texto_corto(exc.reason)}')
    except OSError as exc:
        raise CommandError(
            f'Error de red enviando {tipo} a {url}: {exc}')

    try:
        status, cuerpo = _leer_respuesta(resp)
    except Exception as exc:
        raise CommandError(
            f'No se pudo leer la respuesta del servidor de respaldo: {exc}')

    if isinstance(cuerpo, str):
        cuerpo = cuerpo.encode('utf-8')
    texto = (cuerpo or b'').decode('utf-8', errors='replace')
    try:
        data = json.loads(texto)
    except (ValueError, TypeError):
        data = None

    if not isinstance(data, dict) or data.get('ok') is not True:
        if isinstance(data, dict):
            error = data.get('error') or data.get('mensaje') or texto
        else:
            error = texto
        error = (_texto_corto(error) or 'respuesta inválida')[:200]
        raise CommandError(
            f'El servidor de respaldo rechazó {tipo} '
            f'(HTTP {status}): {error}')

    return {
        'status': status,
        'data': data,
        'sha': sha,
        'ts': ts,
        'bytes': len(payload_bytes),
        'resumen': _resumen_respuesta(data),
    }


class Command(BaseCommand):
    help = (
        'Envía el catálogo JSON y el dump cifrado de la base de datos al '
        'servidor secundario de respaldo (cada 10 minutos vía cron).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--destino',
            dest='destino',
            default=None,
            help='URL base del receptor; sobrescribe BACKUP_DESTINO.',
        )
        parser.add_argument(
            '--solo-catalogo',
            dest='solo_catalogo',
            action='store_true',
            help='No ejecuta mysqldump; envía solo el catálogo JSON.',
        )
        parser.add_argument(
            '--sin-cifrar',
            dest='sin_cifrar',
            action='store_true',
            help='No cifra el dump con openssl (solo pruebas locales).',
        )

    def handle(self, *args, **options):
        destino = (
            options.get('destino')
            or os.environ.get('BACKUP_DESTINO')
            or ''
        ).strip()
        secreto = os.environ.get('BACKUP_SECRETO') or ''
        key = os.environ.get('BACKUP_KEY') or ''

        faltantes = []
        if not destino:
            faltantes.append('BACKUP_DESTINO')
        if not secreto:
            faltantes.append('BACKUP_SECRETO')
        if not key:
            faltantes.append('BACKUP_KEY')
        if faltantes:
            raise CommandError(
                'Faltan variables de entorno: ' + ', '.join(faltantes) +
                '. Defínelas antes de ejecutar enviar_salva.')

        if not destino.startswith(('http://', 'https://')):
            raise CommandError(
                'BACKUP_DESTINO debe ser una URL http:// o https://.')

        solo_catalogo = bool(options.get('solo_catalogo'))
        sin_cifrar = bool(options.get('sin_cifrar'))

        catalogo = construir_catalogo()
        payloads = [
            ('catalogo', NOMBRE_CATALOGO, _bytes_catalogo(catalogo)),
        ]

        if not solo_catalogo:
            nombre_db, datos_db = _construir_payload_db(key, sin_cifrar)
            payloads.append(('db', nombre_db, datos_db))

        enviados = []
        for tipo, nombre, datos in payloads:
            res = _post_payload(destino, tipo, nombre, datos, secreto)
            enviados.append((tipo, res))
            self.stdout.write(
                f'{tipo}: {res["bytes"]} bytes '
                f'sha256={res["sha"][:12]} HTTP {res["status"]} '
                f'respuesta={res["resumen"]}'
            )

        total = sum(res['bytes'] for _, res in enviados)
        tipos = ', '.join(tipo for tipo, _ in enviados)
        self.stdout.write(self.style.SUCCESS(
            f'Salva enviada a {destino}: {tipos} '
            f'({len(enviados)} archivo(s), {total} bytes).'))
