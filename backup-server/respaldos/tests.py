import hashlib
import hmac
import json
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from . import views
from .models import SalvaRecibida, UltimoCatalogo


class ReceptorRespaldosTests(TestCase):
    SECRETO = "test-secret"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._override = override_settings(
            BACKUP_DIR=self._tmp.name,
            MEDIA_ROOT=self._tmp.name,
            BACKUP_SECRETO=self.SECRETO,
        )
        self._override.enable()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._override.disable)
        self.backup_dir = Path(self._tmp.name)

    # -- helpers -----------------------------------------------------------
    def _firma(self, ts, tipo, datos, secreto=None):
        if secreto is None:
            secreto = self.SECRETO
        sha = hashlib.sha256(datos).hexdigest()
        mensaje = f"{ts}|{tipo}|{sha}".encode("utf-8")
        return hmac.new(
            secreto.encode("utf-8"), mensaje, hashlib.sha256
        ).hexdigest()

    def _push(self, tipo, nombre, datos, ts=None, firma=None, secreto=None):
        if ts is None:
            ts = str(int(time.time()))
        else:
            ts = str(ts)
        if firma is None:
            firma = self._firma(ts, tipo, datos, secreto=secreto)
        return self.client.post(
            "/recibir/",
            {
                "tipo": tipo,
                "ts": ts,
                "nombre": nombre,
                "firma": firma,
                "archivo": SimpleUploadedFile("archivo.bin", datos),
            },
        )

    @staticmethod
    def _archivos_db(backup_dir):
        db_dir = Path(backup_dir) / "db"
        if not db_dir.exists():
            return []
        return sorted(p.name for p in db_dir.iterdir() if p.is_file())

    def _token(self):
        return hashlib.sha256(self.SECRETO.encode("utf-8")).hexdigest()

    # -- POST /recibir/ (db) ----------------------------------------------
    def test_recibir_db_valido_guarda_archivo_y_fila(self):
        datos = b"dump-cifrado-de-prueba\x00\xff\x10"
        nombre = "db-20270102-120000.sql.gz.enc"

        resp = self._push("db", nombre, datos)

        self.assertEqual(resp.status_code, 200)
        sha = hashlib.sha256(datos).hexdigest()
        self.assertEqual(
            resp.json(),
            {
                "ok": True,
                "tipo": "db",
                "sha256": sha,
                "retenidos": 1,
            },
        )
        ruta = self.backup_dir / "db" / nombre
        self.assertEqual(ruta.read_bytes(), datos)
        self.assertEqual(self._archivos_db(self.backup_dir), [nombre])

        fila = SalvaRecibida.objects.get()
        self.assertEqual(fila.tipo, "db")
        self.assertEqual(fila.nombre, nombre)
        self.assertEqual(fila.tamano, len(datos))
        self.assertEqual(fila.sha256, sha)
        self.assertIsNotNone(fila.recibida_en)
        self.assertTrue(fila.origen)

    def test_firma_invalida_devuelve_401(self):
        for firma, secreto in (
            ("0" * 64, None),
            (None, "otro-secreto"),
            ("no-es-hex", None),
        ):
            with self.subTest(firma=firma, secreto=secreto):
                resp = self._push(
                    "db",
                    "db-mala.sql.gz.enc",
                    b"datos",
                    firma=firma,
                    secreto=secreto,
                )
                self.assertEqual(resp.status_code, 401)
                data = resp.json()
                self.assertIs(data["ok"], False)
                self.assertIn("error", data)

        self.assertEqual(SalvaRecibida.objects.count(), 0)
        self.assertEqual(self._archivos_db(self.backup_dir), [])

    def test_timestamp_viejo_devuelve_400(self):
        viejo = int(time.time()) - 600
        resp = self._push(
            "db", "db-viejo.sql.gz.enc", b"datos", ts=viejo
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIs(resp.json()["ok"], False)
        self.assertIn("error", resp.json())
        self.assertEqual(SalvaRecibida.objects.count(), 0)
        self.assertEqual(self._archivos_db(self.backup_dir), [])

    def test_nombre_con_traversal_devuelve_400(self):
        nombres_malos = [
            "../../evil.sql.gz.enc",
            "..\\..\\evil.sql.gz.enc",
            "subcarpeta/evil.bin",
            "subcarpeta\\evil.bin",
            "..",
            "a..b",
            ".oculto",
            "",
        ]
        for nombre in nombres_malos:
            with self.subTest(nombre=nombre):
                resp = self._push(
                    "db", nombre, b"contenido", ts=int(time.time())
                )
                self.assertEqual(resp.status_code, 400)
                data = resp.json()
                self.assertIs(data["ok"], False)
                self.assertIn("error", data)

        self.assertEqual(SalvaRecibida.objects.count(), 0)
        self.assertEqual(self._archivos_db(self.backup_dir), [])
        self.assertFalse((self.backup_dir / "evil.sql.gz.enc").exists())
        self.assertFalse((self.backup_dir.parent / "evil.sql.gz.enc").exists())

    def test_tipo_invalido_y_campos_faltantes_devuelven_400(self):
        resp = self._push("otro", "archivo.bin", b"datos")
        self.assertEqual(resp.status_code, 400)
        self.assertIs(resp.json()["ok"], False)

        resp = self.client.post("/recibir/", {"tipo": "db"})
        self.assertEqual(resp.status_code, 400)
        self.assertIs(resp.json()["ok"], False)
        self.assertEqual(SalvaRecibida.objects.count(), 0)

    def test_sin_backup_secreto_configurado_devuelve_503(self):
        with override_settings(BACKUP_SECRETO=""):
            resp = self._push("db", "db-x.enc", b"datos")
        self.assertEqual(resp.status_code, 503)
        self.assertIs(resp.json()["ok"], False)
        self.assertEqual(SalvaRecibida.objects.count(), 0)

    # -- POST /recibir/ (catálogo) ----------------------------------------
    def test_recibir_catalogo_valido_y_health_al_dia(self):
        payload = {
            "productos": [
                {"id": 1, "nombre": "Café de olla"},
                {"id": 2, "nombre": "Té chai"},
            ],
            "categorias": [{"id": 1, "nombre": "Bebidas"}],
            "deudores": [],
            "actualizado": "2027-01-02T12:00:00+00:00",
        }
        datos = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        resp = self._push("catalogo", "catalogo.json", datos)

        self.assertEqual(resp.status_code, 200)
        sha = hashlib.sha256(datos).hexdigest()
        self.assertEqual(
            resp.json(),
            {
                "ok": True,
                "tipo": "catalogo",
                "sha256": sha,
                "catalogo_productos": 2,
            },
        )
        self.assertEqual(
            (self.backup_dir / "catalogo.json").read_bytes(), datos
        )

        catalogo = self.client.get("/catalogo/")
        self.assertEqual(catalogo.status_code, 200)
        self.assertEqual(catalogo.content, datos)
        self.assertTrue(
            catalogo["Content-Type"].startswith("application/json")
        )
        self.assertEqual(catalogo["Cache-Control"], "public, max-age=60")

        health = self.client.get("/health/")
        self.assertEqual(health.status_code, 200)
        data = health.json()
        self.assertEqual(
            set(data),
            {
                "ok",
                "ultima_salva",
                "minutos_desde_ultima",
                "estado",
                "catalogo_actualizado",
                "catalogo_productos",
            },
        )
        self.assertIs(data["ok"], True)
        self.assertEqual(data["estado"], "al dia")
        self.assertIsNotNone(data["ultima_salva"])
        self.assertEqual(data["minutos_desde_ultima"], 0)
        self.assertIsNotNone(data["catalogo_actualizado"])
        self.assertEqual(data["catalogo_productos"], 2)

        fila = SalvaRecibida.objects.get()
        self.assertEqual(fila.tipo, "catalogo")
        self.assertEqual(fila.nombre, "catalogo.json")
        self.assertEqual(fila.tamano, len(datos))
        self.assertEqual(fila.sha256, sha)

        ultimo = UltimoCatalogo.objects.get()
        self.assertEqual(ultimo.pk, 1)
        self.assertEqual(ultimo.productos, 2)
        self.assertEqual(ultimo.sha256, sha)
        self.assertIsNotNone(ultimo.actualizado_en)

    def test_catalogo_invalido_devuelve_400_sin_guardar(self):
        casos = [
            b"esto no es json",
            b"\xff\xfe",
            b'{"productos": "no-es-lista"}',
            b"[1, 2, 3]",
            b'{"categorias": []}',
        ]
        for datos in casos:
            with self.subTest(datos=datos):
                resp = self._push("catalogo", "catalogo.json", datos)
                self.assertEqual(resp.status_code, 400)
                self.assertIs(resp.json()["ok"], False)

        self.assertFalse((self.backup_dir / "catalogo.json").exists())
        self.assertEqual(SalvaRecibida.objects.count(), 0)
        self.assertEqual(UltimoCatalogo.objects.count(), 0)

    def test_catalogo_inexistente_devuelve_503(self):
        resp = self.client.get("/catalogo/")
        self.assertEqual(resp.status_code, 503)
        self.assertIs(resp.json()["ok"], False)

    # -- GET /health/ ------------------------------------------------------
    def test_health_sin_salvas(self):
        resp = self.client.get("/health/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {
                "ok": True,
                "ultima_salva": None,
                "minutos_desde_ultima": None,
                "estado": "sin salvas",
                "catalogo_actualizado": None,
                "catalogo_productos": None,
            },
        )

    def test_health_atrasada_cuando_ultima_salva_tiene_30_min(self):
        fila = SalvaRecibida.objects.create(
            tipo="db",
            nombre="db-vieja.sql.gz.enc",
            tamano=10,
            sha256="a" * 64,
        )
        SalvaRecibida.objects.filter(pk=fila.pk).update(
            recibida_en=timezone.now() - timedelta(minutes=30)
        )

        resp = self.client.get("/health/")

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIs(data["ok"], True)
        self.assertEqual(data["estado"], "atrasada")
        self.assertEqual(data["minutos_desde_ultima"], 30)
        self.assertIsNotNone(data["ultima_salva"])

    def test_health_al_dia_en_el_limite_de_15_min(self):
        fila = SalvaRecibida.objects.create(
            tipo="db",
            nombre="db-limite.sql.gz.enc",
            tamano=10,
            sha256="b" * 64,
        )
        SalvaRecibida.objects.filter(pk=fila.pk).update(
            recibida_en=timezone.now() - timedelta(minutes=15)
        )

        data = self.client.get("/health/").json()
        self.assertEqual(data["minutos_desde_ultima"], 15)
        self.assertEqual(data["estado"], "al dia")

    # -- GET /estado/ y GET /ultima/ --------------------------------------
    def test_estado_y_ultima_rechazan_sin_token_y_aceptan_token_correcto(self):
        datos = b"dump-cifrado-para-descarga"
        nombre = "db-20270102-121000.sql.gz.enc"
        self.assertEqual(self._push("db", nombre, datos).status_code, 200)
        token = self._token()

        for ruta in ("/estado/", "/ultima/"):
            with self.subTest(ruta=ruta, caso="sin token"):
                resp = self.client.get(ruta)
                self.assertEqual(resp.status_code, 401)
                self.assertIs(resp.json()["ok"], False)
            with self.subTest(ruta=ruta, caso="token incorrecto"):
                resp = self.client.get(
                    ruta, HTTP_X_BACKUP_TOKEN="token-incorrecto"
                )
                self.assertEqual(resp.status_code, 401)
                self.assertIs(resp.json()["ok"], False)

        estado = self.client.get("/estado/", HTTP_X_BACKUP_TOKEN=token)
        self.assertEqual(estado.status_code, 200)
        data = estado.json()
        self.assertIs(data["ok"], True)
        self.assertEqual(len(data["salvas"]), 1)
        salva = data["salvas"][0]
        self.assertEqual(salva["tipo"], "db")
        self.assertEqual(salva["nombre"], nombre)
        self.assertEqual(salva["tamano"], len(datos))
        self.assertEqual(
            salva["sha256"], hashlib.sha256(datos).hexdigest()
        )
        self.assertIsNotNone(salva["recibida_en"])
        self.assertIs(data["health"]["ok"], True)
        self.assertEqual(data["health"]["estado"], "al dia")

        ultima = self.client.get("/ultima/", HTTP_X_BACKUP_TOKEN=token)
        self.assertEqual(ultima.status_code, 200)
        self.assertEqual(
            b"".join(ultima.streaming_content), datos
        )
        self.assertEqual(ultima["Content-Type"], "application/octet-stream")
        self.assertIn(nombre, ultima["Content-Disposition"])
        ultima.close()

    def test_ultima_sin_respaldos_devuelve_404_con_token(self):
        resp = self.client.get(
            "/ultima/", HTTP_X_BACKUP_TOKEN=self._token()
        )
        self.assertEqual(resp.status_code, 404)
        self.assertIs(resp.json()["ok"], False)

    def test_estado_lista_como_maximo_30_salvas(self):
        for i in range(35):
            SalvaRecibida.objects.create(
                tipo="catalogo",
                nombre=f"catalogo-{i}.json",
                tamano=1,
                sha256="c" * 64,
            )
        resp = self.client.get(
            "/estado/", HTTP_X_BACKUP_TOKEN=self._token()
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["salvas"]), 30)

    # -- Rotación ----------------------------------------------------------
    def test_rotacion_150_archivos_conserva_maximo_144_db(self):
        db_dir = self.backup_dir / "db"
        db_dir.mkdir(parents=True)
        base = timezone.now()

        # 149 archivos cada 10 minutos (aprox. 24 h 50 min de historial).
        for i in range(149):
            nombre = f"db-{i:03d}.sql.gz.enc"
            datos = f"archivo-{i:03d}".encode("ascii")
            (db_dir / nombre).write_bytes(datos)
            fila = SalvaRecibida.objects.create(
                tipo="db",
                nombre=nombre,
                tamano=len(datos),
                sha256=hashlib.sha256(datos).hexdigest(),
            )
            momento = base - timedelta(minutes=10 * (149 - i))
            SalvaRecibida.objects.filter(pk=fila.pk).update(
                recibida_en=momento
            )

        # El envío número 150 dispara la rotación.
        nombre_nuevo = "db-149.sql.gz.enc"
        datos_nuevo = b"archivo-149"
        resp = self._push("db", nombre_nuevo, datos_nuevo)

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIs(data["ok"], True)
        self.assertEqual(data["retenidos"], 144)
        self.assertEqual(
            SalvaRecibida.objects.filter(tipo="db").count(), 144
        )
        archivos = self._archivos_db(self.backup_dir)
        self.assertEqual(len(archivos), 144)
        self.assertIn(nombre_nuevo, archivos)
        self.assertNotIn("db-000.sql.gz.enc", archivos)
        self.assertFalse(
            any(p.name.endswith(".tmp") for p in db_dir.iterdir())
        )

    def test_rotacion_por_tamano_elimina_los_mas_antiguos(self):
        db_dir = self.backup_dir / "db"
        db_dir.mkdir(parents=True)
        base = timezone.now()
        for i in range(3):
            nombre = f"db-{i}.bin"
            datos = b"x" * 40
            (db_dir / nombre).write_bytes(datos)
            fila = SalvaRecibida.objects.create(
                tipo="db",
                nombre=nombre,
                tamano=len(datos),
                sha256=hashlib.sha256(datos).hexdigest(),
            )
            SalvaRecibida.objects.filter(pk=fila.pk).update(
                recibida_en=base - timedelta(minutes=10 * (3 - i))
            )

        with patch.object(views, "MAX_BYTES_DB", 100):
            retenidos = views._rotar_db()

        self.assertEqual(retenidos, 2)
        self.assertEqual(
            self._archivos_db(self.backup_dir), ["db-1.bin", "db-2.bin"]
        )
        self.assertEqual(
            list(
                SalvaRecibida.objects.filter(tipo="db")
                .order_by("nombre")
                .values_list("nombre", flat=True)
            ),
            ["db-1.bin", "db-2.bin"],
        )
