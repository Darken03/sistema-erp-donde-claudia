"""Vistas del receptor de respaldos.

El receptor es deliberadamente pequeño: recibe archivos firmados, los guarda
en disco, registra metadatos en SQLite y expone estado/catálogo de solo lectura.
No se conecta a internet ni intenta convertir el dump MySQL a SQLite.
"""
import hashlib
import hmac
import json
import os
import re
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from .models import SalvaRecibida, UltimoCatalogo

# ---------------------------------------------------------------------------
# Constantes del protocolo y de la rotación
# ---------------------------------------------------------------------------
VENTANA_TS_SEGUNDOS = 300

# Retención de dumps de BD (tope duro: 144 archivos para no llenar PythonAnywhere Free):
#   - hasta 144 archivos de las últimas 24 h (cadencia de 10 min)
#   - 1 por hora para el resto de los últimos 7 días
#   - 1 por día para los días 7 a 30
#   - se conservan primero los más recientes; luego se aplica el tope de 250 MiB
RETENCION_DB = 144
RETENCION_RECIENTE_HORAS = 24
RETENCION_HORAS_DIAS = 7
RETENCION_DIAS = 30
MAX_BYTES_DB = 250 * 1024 * 1024

TIPOS_VALIDOS = {SalvaRecibida.TIPO_DB, SalvaRecibida.TIPO_CATALOGO}

_RE_NOMBRE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")
_RE_TS = re.compile(r"[0-9]{1,15}")


# ---------------------------------------------------------------------------
# Utilidades generales
# ---------------------------------------------------------------------------
def _json(datos, status=200):
    return JsonResponse(
        datos,
        status=status,
        json_dumps_params={"ensure_ascii": False},
    )


def _error(mensaje, status):
    respuesta = _json({"ok": False, "error": mensaje}, status=status)
    respuesta["Cache-Control"] = "no-store"
    return respuesta


def _iso(dt):
    if timezone.is_aware(dt):
        dt = timezone.localtime(dt)
    return dt.isoformat()


def _backup_dir():
    return Path(settings.BACKUP_DIR)


def _db_dir():
    return _backup_dir() / "db"


def _nombre_seguro(nombre):
    """Acepta solo un nombre base simple: sin rutas, sin '..', sin caracteres raros."""
    if not isinstance(nombre, str):
        return False
    if not _RE_NOMBRE.fullmatch(nombre):
        return False
    if ".." in nombre:
        return False
    return True


def _ruta_db(nombre):
    """Devuelve la ruta del archivo dentro de BACKUP_DIR/db, o None si no es segura."""
    if not _nombre_seguro(nombre):
        return None
    base = _db_dir().resolve()
    ruta = (base / nombre).resolve()
    if ruta.parent != base:
        return None
    return ruta


def _firma_esperada(secreto, ts, tipo, sha256_hex):
    mensaje = f"{ts}|{tipo}|{sha256_hex}".encode("utf-8")
    return hmac.new(secreto.encode("utf-8"), mensaje, hashlib.sha256).hexdigest()


def _sha256_subido(archivo):
    digest = hashlib.sha256()
    total = 0
    archivo.seek(0)
    for chunk in archivo.chunks():
        digest.update(chunk)
        total += len(chunk)
    archivo.seek(0)
    return digest.hexdigest(), total


def _origen(request):
    origen = (request.POST.get("origen") or "").strip()
    if not origen:
        origen = request.META.get("REMOTE_ADDR") or ""
    return origen[:255]


# ---------------------------------------------------------------------------
# Escritura atómica en disco
# ---------------------------------------------------------------------------
def _guardar_subido_atomico(archivo, destino):
    """Escribe el UploadedFile en un .tmp del mismo directorio y hace os.replace."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    archivo.seek(0)
    fd, tmp = tempfile.mkstemp(
        prefix=".tmp-", suffix=".tmp", dir=str(destino.parent)
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            for chunk in archivo.chunks():
                fh.write(chunk)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, destino)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _guardar_bytes_atomico(destino, datos):
    """Igual que _guardar_subido_atomico, pero para bytes ya en memoria."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        prefix=".tmp-", suffix=".tmp", dir=str(destino.parent)
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(datos)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, destino)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Rotación de dumps de base de datos
# ---------------------------------------------------------------------------
def _seleccionar_retenidos_db(filas, ahora):
    """Elige como máximo RETENCION_DB filas (ordenadas de más nueva a más vieja).

    - Hasta 144 archivos de las últimas 24 h (los más recientes).
    - 1 por hora para el resto de los últimos 7 días.
    - 1 por día para los días 7 a 30.
    - Si se supera el tope de 144, tienen prioridad los más recientes.
    """
    limite_reciente = ahora - timedelta(hours=RETENCION_RECIENTE_HORAS)
    limite_horas = ahora - timedelta(days=RETENCION_HORAS_DIAS)
    limite_dias = ahora - timedelta(days=RETENCION_DIAS)

    conservar = []
    ids = set()

    # 1) Ventana reciente (24 h), hasta 144 archivos.
    for fila in filas:
        if len(conservar) >= RETENCION_DB:
            break
        if fila.recibida_en >= limite_reciente:
            conservar.append(fila)
            ids.add(fila.pk)
        else:
            break

    # 2) Un representante por hora entre 24 h y 7 días.
    horas_vistas = set()
    for fila in filas:
        if len(conservar) >= RETENCION_DB:
            break
        if fila.pk in ids:
            continue
        if not (limite_horas <= fila.recibida_en < limite_reciente):
            continue
        clave = timezone.localtime(fila.recibida_en).strftime("%Y%m%d%H")
        if clave in horas_vistas:
            continue
        horas_vistas.add(clave)
        conservar.append(fila)
        ids.add(fila.pk)

    # 3) Un representante por día entre 7 y 30 días.
    dias_vistos = set()
    for fila in filas:
        if len(conservar) >= RETENCION_DB:
            break
        if fila.pk in ids:
            continue
        if not (limite_dias <= fila.recibida_en < limite_horas):
            continue
        clave = timezone.localtime(fila.recibida_en).strftime("%Y%m%d")
        if clave in dias_vistos:
            continue
        dias_vistos.add(clave)
        conservar.append(fila)
        ids.add(fila.pk)

    return conservar


def _tamano_conservado(filas):
    """Suma el tamaño real en disco de los archivos únicos referenciados."""
    vistos = set()
    total = 0
    for fila in filas:
        if fila.nombre in vistos:
            continue
        ruta = _ruta_db(fila.nombre)
        if ruta is None:
            continue
        vistos.add(fila.nombre)
        try:
            total += ruta.stat().st_size
        except OSError:
            pass
    return total


def _rotar_db(ahora=None):
    """Aplica retención y devuelve cuántos registros de BD quedaron conservados."""
    ahora = ahora or timezone.now()
    db_dir = _db_dir()
    db_dir.mkdir(parents=True, exist_ok=True)

    filas = list(
        SalvaRecibida.objects.filter(tipo=SalvaRecibida.TIPO_DB).order_by(
            "-recibida_en", "-id"
        )
    )
    conservar = _seleccionar_retenidos_db(filas, ahora)

    # Tope de tamaño: se eliminan los más antiguos hasta quedar en <= 250 MiB.
    # Si un único archivo supera el tope, también se elimina (el límite manda).
    while conservar and _tamano_conservado(conservar) > MAX_BYTES_DB:
        conservar.pop()

    ids_conservar = {fila.pk for fila in conservar}
    ids_eliminar = [fila.pk for fila in filas if fila.pk not in ids_conservar]
    if ids_eliminar:
        SalvaRecibida.objects.filter(
            pk__in=ids_eliminar, tipo=SalvaRecibida.TIPO_DB
        ).delete()

    # El directorio data/db es administrado solo por el receptor: se borran
    # expirados, huérfanos y .tmp viejos que no correspondan a una fila vigente.
    nombres_conservar = {fila.nombre for fila in conservar}
    for entrada in db_dir.iterdir():
        if entrada.is_file() and entrada.name not in nombres_conservar:
            try:
                entrada.unlink()
            except FileNotFoundError:
                pass

    return len(conservar)


# ---------------------------------------------------------------------------
# Salud y autorización de endpoints protegidos
# ---------------------------------------------------------------------------
def _datos_health():
    ahora = timezone.now()
    ultima = SalvaRecibida.objects.order_by("-recibida_en", "-id").first()
    if ultima is None:
        ultima_iso = None
        minutos = None
        estado = "sin salvas"
    else:
        ultima_iso = _iso(ultima.recibida_en)
        segundos = max(0.0, (ahora - ultima.recibida_en).total_seconds())
        minutos = int(segundos // 60)
        estado = "al dia" if minutos <= 15 else "atrasada"

    catalogo = UltimoCatalogo.objects.filter(pk=1).first()
    return {
        "ok": True,
        "ultima_salva": ultima_iso,
        "minutos_desde_ultima": minutos,
        "estado": estado,
        "catalogo_actualizado": (
            _iso(catalogo.actualizado_en) if catalogo is not None else None
        ),
        "catalogo_productos": (
            catalogo.productos if catalogo is not None else None
        ),
    }


def _token_esperado():
    secreto = getattr(settings, "BACKUP_SECRETO", "") or ""
    if not secreto:
        return None
    return hashlib.sha256(secreto.encode("utf-8")).hexdigest()


def _verificar_token(request):
    """Devuelve una respuesta 401 si falta el token o no coincide; si no, None."""
    esperado = _token_esperado()
    recibido = request.headers.get("X-Backup-Token") or ""
    if esperado is None:
        return _error("No autorizado", 401)
    if not hmac.compare_digest(
        esperado.encode("ascii"), recibido.encode("utf-8")
    ):
        return _error("No autorizado", 401)
    return None


# ---------------------------------------------------------------------------
# POST /recibir/
# ---------------------------------------------------------------------------
# @csrf_exempt está justificado: es un endpoint máquina-a-máquina que no usa
# sesiones, cookies ni formularios del navegador. Cada petición se autentica con
# HMAC-SHA256 (BACKUP_SECRETO) sobre ts|tipo|sha256(archivo) y una ventana de
# timestamp de ±300 s; un token CSRF de navegador no aplica aquí.
@csrf_exempt
def recibir(request):
    if request.method != "POST":
        return _error("Método no permitido; usa POST", 405)

    secreto = getattr(settings, "BACKUP_SECRETO", "") or ""
    if not secreto:
        return _error("BACKUP_SECRETO no está configurado en el servidor", 503)

    tipo = (request.POST.get("tipo") or "").strip()
    ts = (request.POST.get("ts") or "").strip()
    nombre = request.POST.get("nombre") or ""
    firma = (request.POST.get("firma") or "").strip().lower()
    archivo = request.FILES.get("archivo")

    if not tipo or not ts or not nombre or not firma or archivo is None:
        return _error(
            "Faltan campos obligatorios: tipo, ts, nombre, firma, archivo", 400
        )

    if tipo not in TIPOS_VALIDOS:
        return _error("tipo inválido; usa 'db' o 'catalogo'", 400)

    if not _RE_TS.fullmatch(ts):
        return _error("ts inválido; debe ser un epoch Unix en segundos", 400)
    if abs(int(time.time()) - int(ts)) > VENTANA_TS_SEGUNDOS:
        return _error("ts fuera de la ventana permitida (±300 s)", 400)

    if not _nombre_seguro(nombre):
        return _error(
            "nombre inválido; usa un nombre base sin rutas ni '..'", 400
        )

    try:
        sha256_hex, tamano = _sha256_subido(archivo)
    except OSError:
        return _error("No se pudo leer el archivo recibido", 400)

    esperada = _firma_esperada(secreto, ts, tipo, sha256_hex)
    if not hmac.compare_digest(
        esperada.encode("ascii"), firma.encode("utf-8")
    ):
        return _error("Firma inválida", 401)

    origen = _origen(request)

    if tipo == SalvaRecibida.TIPO_DB:
        db_dir = _db_dir()
        db_dir.mkdir(parents=True, exist_ok=True)
        _guardar_subido_atomico(archivo, db_dir / nombre)
        SalvaRecibida.objects.create(
            tipo=SalvaRecibida.TIPO_DB,
            nombre=nombre,
            tamano=tamano,
            sha256=sha256_hex,
            origen=origen,
        )
        retenidos = _rotar_db()
        return _json(
            {
                "ok": True,
                "tipo": SalvaRecibida.TIPO_DB,
                "sha256": sha256_hex,
                "retenidos": retenidos,
            }
        )

    # tipo == 'catalogo'
    try:
        archivo.seek(0)
        datos = archivo.read()
    except OSError:
        return _error("No se pudo leer el archivo recibido", 400)

    try:
        catalogo = json.loads(datos.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _error("El catálogo no es JSON UTF-8 válido", 400)

    if not isinstance(catalogo, dict) or not isinstance(
        catalogo.get("productos"), list
    ):
        return _error(
            "El catálogo debe ser un objeto JSON con una lista 'productos'", 400
        )

    backup_dir = _backup_dir()
    backup_dir.mkdir(parents=True, exist_ok=True)
    _guardar_bytes_atomico(backup_dir / "catalogo.json", datos)

    version = catalogo.get("version")
    version = "" if version is None else str(version)[:64]
    cantidad = len(catalogo["productos"])
    ahora = timezone.now()
    UltimoCatalogo.objects.update_or_create(
        pk=1,
        defaults={
            "actualizado_en": ahora,
            "version": version,
            "productos": cantidad,
            "sha256": sha256_hex,
        },
    )
    SalvaRecibida.objects.create(
        tipo=SalvaRecibida.TIPO_CATALOGO,
        nombre=nombre,
        tamano=len(datos),
        sha256=sha256_hex,
        origen=origen,
    )
    return _json(
        {
            "ok": True,
            "tipo": SalvaRecibida.TIPO_CATALOGO,
            "sha256": sha256_hex,
            "catalogo_productos": cantidad,
        }
    )


# ---------------------------------------------------------------------------
# GET /health/
# ---------------------------------------------------------------------------
@never_cache
def health(request):
    if request.method != "GET":
        return _error("Método no permitido; usa GET", 405)
    return _json(_datos_health())


# ---------------------------------------------------------------------------
# GET /catalogo/  (lectura pública, caché corta de 60 s)
# ---------------------------------------------------------------------------
def catalogo(request):
    if request.method != "GET":
        return _error("Método no permitido; usa GET", 405)

    ruta = _backup_dir() / "catalogo.json"
    try:
        datos = ruta.read_bytes()
    except OSError:
        return _error("Catálogo no disponible", 503)

    respuesta = HttpResponse(datos, content_type="application/json")
    respuesta["Cache-Control"] = "public, max-age=60"
    return respuesta


# ---------------------------------------------------------------------------
# GET /estado/  (protegido con X-Backup-Token)
# ---------------------------------------------------------------------------
@never_cache
def estado(request):
    if request.method != "GET":
        return _error("Método no permitido; usa GET", 405)

    no_autorizado = _verificar_token(request)
    if no_autorizado is not None:
        return no_autorizado

    filas = SalvaRecibida.objects.order_by("-recibida_en", "-id")[:30]
    salvas = [
        {
            "id": fila.id,
            "tipo": fila.tipo,
            "nombre": fila.nombre,
            "tamano": fila.tamano,
            "sha256": fila.sha256,
            "recibida_en": _iso(fila.recibida_en),
            "origen": fila.origen,
        }
        for fila in filas
    ]
    return _json({"ok": True, "salvas": salvas, "health": _datos_health()})


# ---------------------------------------------------------------------------
# GET /ultima/  (protegido con X-Backup-Token; descarga el dump 'db' más reciente)
# ---------------------------------------------------------------------------
@never_cache
def ultima(request):
    if request.method != "GET":
        return _error("Método no permitido; usa GET", 405)

    no_autorizado = _verificar_token(request)
    if no_autorizado is not None:
        return no_autorizado

    fila = (
        SalvaRecibida.objects.filter(tipo=SalvaRecibida.TIPO_DB)
        .order_by("-recibida_en", "-id")
        .first()
    )
    if fila is None:
        return _error("No hay respaldo de base de datos disponible", 404)

    ruta = _ruta_db(fila.nombre)
    if ruta is None or not ruta.is_file():
        return _error("Archivo de respaldo no encontrado", 404)

    try:
        archivo = open(ruta, "rb")
    except OSError:
        return _error("Archivo de respaldo no encontrado", 404)

    return FileResponse(
        archivo,
        content_type="application/octet-stream",
        as_attachment=True,
        filename=fila.nombre,
    )
