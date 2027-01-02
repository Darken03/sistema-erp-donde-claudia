"""Pruebas del comando enviar_salva: catálogo JSON + dump cifrado firmado."""
import gzip
import hashlib
import hmac
import io
import json
import os
import subprocess
import time
import warnings
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from email.parser import BytesParser
from email.policy import default as email_policy
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from .models import AbonoDeuda, Categoria, Deuda, Deudor, Producto


@contextmanager
def _override_databases(db):
    """override_settings(DATABASES=...) silenciando el aviso de Django."""
    with warnings.catch_warnings():
        warnings.filterwarnings(
            'ignore', message='Overriding setting DATABASES')
        with override_settings(DATABASES={'default': db}):
            yield


@contextmanager
def _env_salva(omit=(), **extra):
    """Fija las variables BACKUP_* y restaura el entorno al salir."""
    valores = {
        'BACKUP_DESTINO': 'https://backup.test',
        'BACKUP_SECRETO': 'sec',
        'BACKUP_KEY': 'key',
    }
    valores.update(extra)
    for clave in omit:
        valores.pop(clave, None)
    with mock.patch.dict(os.environ, {}, clear=False):
        for clave in ('BACKUP_DESTINO', 'BACKUP_SECRETO', 'BACKUP_KEY'):
            os.environ.pop(clave, None)
        os.environ.update(valores)
        yield


class _RespuestaFake:
    """Respuesta mínima de urllib.request.urlopen para las pruebas."""

    def __init__(self, payload, status=200):
        if isinstance(payload, bytes):
            self._body = payload
        elif isinstance(payload, str):
            self._body = payload.encode('utf-8')
        else:
            self._body = json.dumps(payload).encode('utf-8')
        self.status = status
        self.closed = False

    def read(self):
        return self._body

    def close(self):
        self.closed = True


def _parse_multipart(req):
    """Extrae campos y archivo del cuerpo multipart de un Request de urllib."""
    content_type = req.get_header('Content-type')
    raw = (
        f'Content-Type: {content_type}\r\n'
        f'MIME-Version: 1.0\r\n\r\n'
    ).encode('utf-8') + req.data
    msg = BytesParser(policy=email_policy).parsebytes(raw)
    campos = {}
    for part in msg.iter_parts():
        nombre = part.get_param('name', header='content-disposition')
        filename = part.get_filename()
        payload = part.get_payload(decode=True)
        if filename is not None:
            campos['archivo_nombre'] = filename
            campos['archivo_content_type'] = part.get_content_type()
            campos['archivo'] = payload
        else:
            campos[nombre] = payload.decode('utf-8')
    return campos


def _firma_esperada(secreto, ts, tipo, archivo_bytes):
    sha = hashlib.sha256(archivo_bytes).hexdigest()
    mensaje = f'{ts}|{tipo}|{sha}'.encode('utf-8')
    return hmac.new(
        secreto.encode('utf-8'), mensaje, hashlib.sha256).hexdigest()


class EnviarSalvaCommandTests(TestCase):
    def setUp(self):
        self.cat = Categoria.objects.create(nombre='Bebidas')
        Categoria.objects.create(nombre='Sin productos')
        self.prod = Producto.objects.create(
            nombre='Café', codigo='PRD-001', codigo_barras='7501',
            unidad_medida='unidades', precio_compra=Decimal('2'),
            precio_venta=Decimal('5'), stock=Decimal('10'),
            categoria=self.cat, activo=True, visible_pos=True,
        )
        # No deben salir en el catálogo:
        Producto.objects.create(
            nombre='Oculto', codigo='PRD-002', precio_venta=Decimal('3'),
            stock=Decimal('10'), categoria=self.cat, activo=False,
        )
        Producto.objects.create(
            nombre='Sin stock', codigo='PRD-003', precio_venta=Decimal('3'),
            stock=Decimal('0'), categoria=self.cat, visible_pos=True,
        )
        Producto.objects.create(
            nombre='No visible POS', codigo='PRD-004',
            precio_venta=Decimal('4'), stock=Decimal('8'),
            categoria=self.cat, visible_pos=False,
        )
        self.deudor = Deudor.objects.create(
            nombre='Ana', apellido='Pérez', alias='Anita')
        self.deuda = Deuda.objects.create(
            numero_deuda='DEU-000001', deudor=self.deudor,
            tipo='dinero', monto=Decimal('100'))
        AbonoDeuda.objects.create(
            deuda=self.deuda, monto=Decimal('30'), metodo='efectivo')

    @mock.patch('urllib.request.urlopen')
    def test_catalogo_payload_y_firma(self, mock_urlopen):
        mock_urlopen.return_value = _RespuestaFake(
            {'ok': True, 'archivo': 'catalogo.json'})

        with _env_salva():
            call_command(
                'enviar_salva', '--solo-catalogo', '--sin-cifrar',
                stdout=io.StringIO())

        self.assertEqual(mock_urlopen.call_count, 1)
        req = mock_urlopen.call_args.args[0]
        self.assertEqual(req.full_url, 'https://backup.test/recibir/')
        self.assertEqual(req.get_method(), 'POST')
        self.assertEqual(mock_urlopen.call_args.kwargs.get('timeout'), 90)

        # El cuerpo multipart contiene el campo tipo=catalogo.
        self.assertIn(b'name="tipo"', req.data)
        self.assertRegex(req.data, rb'name="tipo"\r\n\r\ncatalogo\r\n')

        campos = _parse_multipart(req)
        self.assertEqual(campos['tipo'], 'catalogo')
        self.assertEqual(campos['nombre'], 'catalogo.json')
        self.assertEqual(campos['archivo_nombre'], 'catalogo.json')
        self.assertEqual(
            campos['archivo_content_type'], 'application/octet-stream')

        payload = json.loads(campos['archivo'].decode('utf-8'))
        self.assertEqual(
            set(payload.keys()),
            {'productos', 'categorias', 'deudores', 'actualizado'})
        self.assertEqual(
            [p['id'] for p in payload['productos']], [self.prod.id])
        prod = payload['productos'][0]
        self.assertEqual(prod['nombre'], 'Café')
        self.assertEqual(prod['precio'], '5.00')
        self.assertEqual(prod['stock'], '10.000')
        self.assertEqual(prod['categoria'], 'Bebidas')
        self.assertEqual(prod['categoria_id'], self.cat.id)
        self.assertIn('presentaciones', prod)
        self.assertEqual(prod['presentaciones'][0]['nombre'], 'Unidad')
        self.assertEqual(
            payload['categorias'],
            [{'id': self.cat.id, 'nombre': 'Bebidas'}])
        self.assertEqual(len(payload['deudores']), 1)
        self.assertEqual(payload['deudores'][0], {
            'id': self.deudor.id,
            'nombre': 'Ana',
            'apellido': 'Pérez',
            'alias': 'Anita',
            'nombre_display': 'Ana Pérez (Anita)',
            'saldo': '70.00',
        })
        # actualizado es una fecha ISO válida.
        datetime.fromisoformat(payload['actualizado'])

        ts = campos['ts']
        self.assertLess(abs(int(ts) - int(time.time())), 60)
        self.assertEqual(
            campos['firma'],
            _firma_esperada('sec', ts, 'catalogo', campos['archivo']))

    @mock.patch('core.management.commands.enviar_salva.subprocess.run')
    @mock.patch('urllib.request.urlopen')
    def test_db_envia_dump_cifrado(self, mock_urlopen, mock_run):
        sql = b'-- dump SQL\nCREATE TABLE ejemplo (id INT);\n'
        cifrado = b'PAYLOAD-CIFRADO-BINARIO\x00\xff'
        mock_run.side_effect = [
            subprocess.CompletedProcess(
                ['mysqldump'], 0, stdout=sql, stderr=b''),
            subprocess.CompletedProcess(
                ['openssl'], 0, stdout=cifrado, stderr=b''),
        ]
        mock_urlopen.side_effect = [
            _RespuestaFake({'ok': True, 'archivo': 'catalogo.json'}),
            _RespuestaFake({'ok': True, 'archivo': 'db-xxx.sql.gz.enc'}),
        ]
        db_mysql = {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': 'algomio_dondeclaudia',
            'USER': 'erp_user',
            'PASSWORD': 'pw-super-secreta',
            'HOST': 'db.local',
            'PORT': '3306',
        }

        with _env_salva():
            with _override_databases(db_mysql):
                call_command('enviar_salva', stdout=io.StringIO())

        # Dos POST: primero catálogo, después db.
        self.assertEqual(mock_urlopen.call_count, 2)
        req_cat = mock_urlopen.call_args_list[0].args[0]
        req_db = mock_urlopen.call_args_list[1].args[0]
        cat_campos = _parse_multipart(req_cat)
        db_campos = _parse_multipart(req_db)
        self.assertEqual(cat_campos['tipo'], 'catalogo')
        self.assertEqual(db_campos['tipo'], 'db')

        self.assertRegex(
            db_campos['nombre'], r'^db-\d{8}-\d{6}\.sql\.gz\.enc$')
        self.assertEqual(db_campos['archivo_nombre'], db_campos['nombre'])
        self.assertEqual(db_campos['archivo'], cifrado)
        self.assertEqual(
            db_campos['firma'],
            _firma_esperada('sec', db_campos['ts'], 'db', cifrado))
        self.assertEqual(
            cat_campos['firma'],
            _firma_esperada(
                'sec', cat_campos['ts'], 'catalogo', cat_campos['archivo']))

        # mysqldump: flags pedidos, credenciales por entorno (nunca en argv).
        self.assertEqual(mock_run.call_count, 2)
        dump_call, ssl_call = mock_run.call_args_list
        dump_cmd = dump_call.args[0]
        self.assertEqual(dump_cmd[0], 'mysqldump')
        for flag in ('--single-transaction', '--quick', '--routines',
                     '--triggers'):
            self.assertIn(flag, dump_cmd)
        self.assertEqual(dump_cmd[dump_cmd.index('-u') + 1], 'erp_user')
        self.assertEqual(dump_cmd[dump_cmd.index('-h') + 1], 'db.local')
        self.assertEqual(dump_cmd[-1], 'algomio_dondeclaudia')
        self.assertNotIn('pw-super-secreta', dump_cmd)
        self.assertNotIn('-p', dump_cmd)
        self.assertEqual(
            dump_call.kwargs['env']['MYSQL_PWD'], 'pw-super-secreta')

        # openssl: AES-256-CBC con PBKDF2 y la clave por entorno.
        ssl_cmd = ssl_call.args[0]
        self.assertEqual(
            ssl_cmd[:5],
            ['openssl', 'enc', '-aes-256-cbc', '-pbkdf2', '-salt'])
        idx = ssl_cmd.index('-pass')
        self.assertEqual(ssl_cmd[idx + 1], 'env:BACKUP_KEY')
        self.assertEqual(ssl_call.kwargs['env']['BACKUP_KEY'], 'key')
        self.assertNotIn('key', ssl_cmd)
        # Lo que se cifra es el gzip del dump SQL.
        self.assertEqual(
            gzip.decompress(ssl_call.kwargs['input']), sql)

    @mock.patch('urllib.request.urlopen')
    def test_falla_sin_env(self, mock_urlopen):
        with _env_salva(omit=('BACKUP_SECRETO',)):
            with self.assertRaises(CommandError) as ctx:
                call_command(
                    'enviar_salva', '--solo-catalogo', '--sin-cifrar',
                    stdout=io.StringIO())
        self.assertIn('BACKUP_SECRETO', str(ctx.exception))
        mock_urlopen.assert_not_called()

    @mock.patch('urllib.request.urlopen')
    def test_respuesta_rechazada_levanta_error(self, mock_urlopen):
        mock_urlopen.return_value = _RespuestaFake(
            {'ok': False, 'error': 'firma inválida'})
        with _env_salva():
            with self.assertRaises(CommandError) as ctx:
                call_command(
                    'enviar_salva', '--solo-catalogo', '--sin-cifrar',
                    stdout=io.StringIO())
        mensaje = str(ctx.exception)
        self.assertIn('firma inválida', mensaje)
        self.assertIn('200', mensaje)

    @mock.patch('core.management.commands.enviar_salva.subprocess.run')
    @mock.patch('urllib.request.urlopen')
    def test_falta_mysqldump_da_pista(self, mock_urlopen, mock_run):
        mock_run.side_effect = FileNotFoundError('mysqldump')
        db_mysql = {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': 'algomio_dondeclaudia',
            'USER': 'erp_user',
            'PASSWORD': 'pw',
            'HOST': 'localhost',
            'PORT': '3306',
        }
        with _env_salva():
            with _override_databases(db_mysql):
                with self.assertRaises(CommandError) as ctx:
                    call_command('enviar_salva', stdout=io.StringIO())
        self.assertIn('mysqldump', str(ctx.exception))
        mock_urlopen.assert_not_called()

    @mock.patch('urllib.request.urlopen')
    def test_sqlite_sin_cifrar_envia_gz(self, mock_urlopen):
        mock_urlopen.side_effect = [
            _RespuestaFake({'ok': True}),
            _RespuestaFake({'ok': True}),
        ]
        db_sqlite = {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': ':memory:',
            'USER': '',
            'PASSWORD': '',
            'HOST': '',
            'PORT': '',
        }
        with _env_salva():
            with _override_databases(db_sqlite):
                call_command(
                    'enviar_salva', '--sin-cifrar', stdout=io.StringIO())
        self.assertEqual(mock_urlopen.call_count, 2)
        campos = _parse_multipart(mock_urlopen.call_args_list[1].args[0])
        self.assertEqual(campos['tipo'], 'db')
        self.assertRegex(
            campos['nombre'], r'^db-sqlite-\d{8}-\d{6}\.sql\.gz$')
        sql = gzip.decompress(campos['archivo'])
        self.assertIn(b'CREATE TABLE', sql)
        self.assertEqual(
            campos['firma'],
            _firma_esperada('sec', campos['ts'], 'db', campos['archivo']))
