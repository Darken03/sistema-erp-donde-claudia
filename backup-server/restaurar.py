#!/usr/bin/env python
"""Restauración y verificación de respaldos del ERP (receptor Donde Claudia).

El emisor (ERP) genera un volcado MySQL con mysqldump, lo comprime con gzip y
lo cifra con OpenSSL AES-256-CBC + PBKDF2. Este script:

  1. Descifra con openssl (usando BACKUP_KEY) y descomprime gzip a un .sql
     (modo normal), o lo verifica en un archivo temporal (--verificar).
  2. Imprime instrucciones claras para restaurar el .sql en MySQL en CPanel:
         mysql -u USUARIO -p NOMBRE_BD < dump.sql
  3. Con --verificar valida openssl + gzip y cuenta las tablas del SQL
     (líneas CREATE TABLE). Si se indica --fixture, además crea una base
     SQLite temporal con Django, ejecuta migrate y loaddata del fixture.

LIMITACIONES HONESTAS:
  - NO convierte un dump MySQL a SQLite. El .sql debe restaurarse en MySQL/MariaDB.
  - El receptor guarda metadatos en SQLite; NO es la base de datos del ERP.
  - --fixture sirve para probar el mecanismo migrate + loaddata de Django con
    modelos instalados en ESTE proyecto (respaldos.salvarecibida y
    respaldos.ultimocatalogo). Un fixture con modelos del ERP (core.*) no se
    puede cargar aquí porque el receptor no define esos modelos.
  - Los respaldos de desarrollo generados desde SQLite son una imagen SQLite
    (cabecera "SQLite format 3"), no SQL de MySQL. El script los detecta y los
    trata como .sqlite, sin disfrazarlos de .sql.
"""
import argparse
import gzip
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
SQLITE_MAGIC = b"SQLite format 3\x00"

# mysqldump escribe cada CREATE TABLE al inicio de una línea:
#   CREATE TABLE `tabla` (
CREATE_TABLE_RE = re.compile(
    r"^[ \t]*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?:`([^`\n]+)`|([A-Za-z0-9_$]+))",
    re.IGNORECASE | re.MULTILINE,
)


class RestauracionError(Exception):
    """Error controlado de restauración/verificación."""


# ---------------------------------------------------------------------------
# Descifrado / descompresión
# ---------------------------------------------------------------------------
def _descifrar_openssl(datos_cifrados):
    """Descifra con el mismo esquema que usa el emisor: AES-256-CBC + PBKDF2."""
    key = os.environ.get("BACKUP_KEY") or ""
    if not key:
        raise RestauracionError(
            "BACKUP_KEY no está definido en el entorno. "
            "Exporta la misma frase usada por el emisor: "
            "export BACKUP_KEY='...'"
        )

    cmd = [
        "openssl",
        "enc",
        "-d",
        "-aes-256-cbc",
        "-pbkdf2",
        "-pass",
        "env:BACKUP_KEY",
    ]
    env = os.environ.copy()
    env.pop("BACKUP_SECRETO", None)
    env.pop("MYSQL_PWD", None)
    env["BACKUP_KEY"] = key

    try:
        proc = subprocess.run(
            cmd,
            input=datos_cifrados,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RestauracionError(
            "No se encontró el ejecutable 'openssl' en el PATH. "
            "En PythonAnywhere normalmente ya está instalado; "
            "en local instala OpenSSL y agrégalo al PATH."
        ) from exc
    except OSError as exc:
        raise RestauracionError(f"No se pudo ejecutar openssl: {exc}") from exc

    if proc.returncode != 0:
        detalle = " ".join(
            (proc.stderr or b"").decode("utf-8", errors="replace").split()
        )[:300]
        raise RestauracionError(
            "openssl no pudo descifrar el archivo "
            f"(código {proc.returncode}): {detalle or 'sin detalle'}. "
            "Verifica BACKUP_KEY y que el archivo sea el .enc original."
        )
    return proc.stdout


def _descomprimir_gzip(datos):
    if not datos.startswith(b"\x1f\x8b"):
        raise RestauracionError(
            "El contenido descifrado no es gzip válido "
            "(falta la cabecera 1f 8b)."
        )
    try:
        return gzip.decompress(datos)
    except (OSError, EOFError, zlib.error) as exc:
        raise RestauracionError(
            f"El archivo gzip está corrupto o incompleto: {exc}"
        ) from exc


def _cargar_archivo(archivo):
    """Devuelve (ruta, bytes_descifrados_y_descomprimidos, estaba_cifrado)."""
    ruta = Path(archivo).expanduser()
    if not ruta.is_file():
        raise RestauracionError(f"No existe el archivo de respaldo: {ruta}")

    try:
        datos = ruta.read_bytes()
    except OSError as exc:
        raise RestauracionError(f"No se pudo leer {ruta}: {exc}") from exc

    cifrado = ruta.name.lower().endswith(".enc")
    if cifrado:
        datos = _descifrar_openssl(datos)
        # Si openssl devolvió datos que no son gzip, _descomprimir_gzip falla
        # con un mensaje claro (clave incorrecta o archivo que no corresponde).
    datos = _descomprimir_gzip(datos)
    return ruta, datos, cifrado


# ---------------------------------------------------------------------------
# Utilidades de formato y inspección
# ---------------------------------------------------------------------------
def _nombre_salida_por_defecto(archivo, es_sqlite):
    nombre = Path(archivo).name
    for sufijo in (".enc", ".gz"):
        if nombre.lower().endswith(sufijo):
            nombre = nombre[: -len(sufijo)]
    if es_sqlite:
        if nombre.lower().endswith(".sql"):
            nombre = nombre[:-4] + ".sqlite"
        elif not nombre.lower().endswith((".sqlite", ".sqlite3")):
            nombre += ".sqlite"
    else:
        if not nombre.lower().endswith(".sql"):
            nombre += ".sql"
    return nombre


def _tablas_sql(datos_sql):
    texto = datos_sql.decode("utf-8", errors="replace")
    tablas = []
    vistas = set()
    for match in CREATE_TABLE_RE.finditer(texto):
        nombre = match.group(1) or match.group(2)
        if nombre not in vistas:
            vistas.add(nombre)
            tablas.append(nombre)
    return tablas


def _inspeccionar_sqlite(ruta):
    try:
        con = sqlite3.connect(str(ruta))
    except sqlite3.Error as exc:
        raise RestauracionError(f"No se pudo abrir la SQLite: {exc}") from exc
    try:
        integridad = con.execute("PRAGMA integrity_check").fetchone()[0]
        tablas = con.execute(
            "SELECT count(*) FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0]
    except sqlite3.Error as exc:
        raise RestauracionError(f"La imagen SQLite está corrupta: {exc}") from exc
    finally:
        con.close()
    return integridad, tablas


def _imprimir_instrucciones_mysql(ruta_sql):
    print()
    print("Restauración en MySQL (CPanel):")
    print("  1. Haz un respaldo de la base de datos actual antes de sobrescribirla.")
    print("  2. Sube el archivo .sql a CPanel (Administrador de archivos) o ejecútalo desde la terminal.")
    print("  3. Selecciona la base de datos destino (el dump no incluye CREATE DATABASE).")
    print("  4. Ejecuta en la terminal de CPanel:")
    print("       mysql -u USUARIO -p NOMBRE_BD < dump.sql")
    print(f"     (sustituye USUARIO, NOMBRE_BD y dump.sql por la ruta real: {ruta_sql})")
    print("     También puedes usar phpMyAdmin > selecciona la BD > Importar > elige el .sql.")
    print("  Nota: este script NO convierte MySQL a SQLite; el .sql se restaura en MySQL/MariaDB.")


def _imprimir_instrucciones_sqlite(ruta_sqlite):
    print()
    print("El archivo es una imagen SQLite (respaldo de desarrollo), NO un dump SQL de MySQL.")
    print("No lo cargues con 'mysql < ...'. Para un ERP que usa SQLite:")
    print("  1. Detén la aplicación.")
    print(f"  2. Sustituye el archivo de base de datos del ERP por: {ruta_sqlite}")
    print("  3. Reinicia la aplicación y verifica.")
    print("Para inspeccionarlo: sqlite3 archivo.sqlite '.tables'")


# ---------------------------------------------------------------------------
# Procesamiento del archivo de respaldo
# ---------------------------------------------------------------------------
def _procesar_archivo(archivo, salida, verificar):
    ruta, datos, cifrado = _cargar_archivo(archivo)
    es_sqlite = datos.startswith(SQLITE_MAGIC)
    nombre_defecto = _nombre_salida_por_defecto(ruta, es_sqlite)

    if salida:
        ruta_salida = Path(salida).expanduser()
        if ruta_salida.is_dir():
            ruta_salida = ruta_salida / nombre_defecto
    elif verificar:
        ruta_salida = None  # se usará un directorio temporal y se borrará
    else:
        ruta_salida = Path.cwd() / nombre_defecto

    tmpdir = None
    try:
        if ruta_salida is None:
            tmpdir = tempfile.TemporaryDirectory(prefix="restaurar_verif_")
            ruta_salida = Path(tmpdir.name) / nombre_defecto

        try:
            ruta_salida.parent.mkdir(parents=True, exist_ok=True)
            ruta_salida.write_bytes(datos)
        except OSError as exc:
            raise RestauracionError(
                f"No se pudo escribir el archivo de salida {ruta_salida}: {exc}"
            ) from exc

        print(f"Entrada: {ruta}")
        print(
            "OpenSSL: "
            + ("descifrado OK" if cifrado else "sin cifrado (.enc ausente)")
            + " | gzip: OK"
        )

        salida_conservada = (not verificar) or bool(salida)
        if salida_conservada:
            print(f"Salida: {ruta_salida}")
        else:
            print("Salida: archivo temporal (se elimina al terminar la verificación)")

        if es_sqlite:
            integridad, num_tablas = _inspeccionar_sqlite(ruta_salida)
            print("Formato detectado: imagen SQLite (NO es SQL de MySQL).")
            print(f"PRAGMA integrity_check: {integridad}")
            print(f"-- Totalidad de tablas: {num_tablas}")
            if str(integridad).lower() != "ok":
                raise RestauracionError(
                    f"PRAGMA integrity_check reportó problemas: {integridad}"
                )
            if not verificar:
                _imprimir_instrucciones_sqlite(ruta_salida.resolve())
            else:
                print("Verificación de integridad SQLite: OK.")
        else:
            tablas = _tablas_sql(datos)
            print(f"Bytes SQL descomprimidos: {len(datos)}")
            print(f"-- Totalidad de tablas: {len(tablas)}")
            if tablas:
                print("Tablas detectadas: " + ", ".join(tablas))
            if verificar:
                print("Verificación de integridad: OK (openssl + gzip + SQL legible).")
            else:
                _imprimir_instrucciones_mysql(ruta_salida.resolve())
    finally:
        if tmpdir is not None:
            tmpdir.cleanup()


# ---------------------------------------------------------------------------
# Drill de fixture JSON en SQLite temporal con Django
# ---------------------------------------------------------------------------
def _verificar_fixture(fixture_arg):
    fixture = Path(fixture_arg).expanduser()
    if not fixture.is_file():
        raise RestauracionError(f"No existe el fixture JSON: {fixture}")

    if str(PROJECT_DIR) not in sys.path:
        sys.path.insert(0, str(PROJECT_DIR))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backup_server.settings")

    with tempfile.TemporaryDirectory(prefix="restaurar_fixture_") as tmp:
        db_path = Path(tmp) / "drill.sqlite3"

        # Apuntamos la conexión de Django a una SQLite temporal ANTES de
        # django.setup(), para no tocar jamás data/backup.db del receptor.
        from django.conf import settings

        settings.DATABASES["default"]["NAME"] = str(db_path)

        import django

        django.setup()

        from django.core.management import call_command
        from django.db import connections

        try:
            call_command("migrate", verbosity=0, interactive=False)
            call_command("loaddata", str(fixture.resolve()), verbosity=0)

            from respaldos.models import SalvaRecibida, UltimoCatalogo

            n_salvas = SalvaRecibida.objects.count()
            n_catalogo = UltimoCatalogo.objects.count()
            with connections["default"].cursor() as cursor:
                cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' "
                    "AND name LIKE 'respaldos_%' ORDER BY name"
                )
                tablas = [fila[0] for fila in cursor.fetchall()]
        except Exception as exc:  # Django CommandError, DatabaseError, etc.
            raise RestauracionError(
                "No se pudo cargar el fixture en la SQLite temporal: "
                f"{exc}"
            ) from exc
        finally:
            connections.close_all()

        print()
        print("-- Verificación de fixture en SQLite temporal (drill de Django):")
        print("--   migrate: OK")
        print(f"--   loaddata {fixture.name}: OK")
        print(
            f"--   Filas cargadas: SalvaRecibida={n_salvas}, "
            f"UltimoCatalogo={n_catalogo}"
        )
        print(
            "--   Tablas del proyecto en la SQLite temporal: "
            + (", ".join(tablas) if tablas else "(ninguna)")
        )
        print("--   La base temporal se elimina al terminar; no se tocó data/backup.db.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Descifra/descomprime un respaldo del ERP y muestra cómo restaurarlo "
            "en MySQL (CPanel). Con --verificar solo valida integridad y cuenta tablas."
        )
    )
    parser.add_argument(
        "archivo",
        nargs="?",
        help="Archivo de respaldo (.sql.gz.enc, .sql.gz o imagen SQLite .gz[.enc]).",
    )
    parser.add_argument(
        "-o",
        "--salida",
        help="Ruta del .sql (o .sqlite) de salida. Por defecto: nombre derivado en el directorio actual.",
    )
    parser.add_argument(
        "--verificar",
        action="store_true",
        help="Verifica openssl+gzip y cuenta tablas del SQL sin dejar el .sql (salvo que se indique --salida).",
    )
    parser.add_argument(
        "--fixture",
        metavar="JSON",
        help="Fixture JSON para probar migrate + loaddata en una SQLite temporal (requiere --verificar).",
    )
    args = parser.parse_args(argv)

    if args.fixture and not args.verificar:
        parser.error("--fixture solo puede usarse junto con --verificar")
    if not args.archivo and not (args.verificar and args.fixture):
        parser.error(
            "indica el archivo de respaldo; o usa --verificar --fixture JSON"
        )
    if not args.verificar and not args.archivo:
        parser.error("el archivo de respaldo es obligatorio si no usas --verificar")

    try:
        if args.archivo:
            _procesar_archivo(args.archivo, args.salida, args.verificar)
        if args.fixture:
            _verificar_fixture(args.fixture)
    except RestauracionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
