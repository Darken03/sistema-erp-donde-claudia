# Despliegue en CPanel (CloudLinux + Passenger + LiteSpeed)

## Por qué se veían vistas desactualizadas

1. **HTML en caché / bfcache.** Solo algunas vistas tenían `@never_cache`. Al volver
   atrás, el navegador restauraba la página anterior con datos viejos. Ahora
   `core.middleware.NoCacheHTMLMiddleware` envía `no-store` en **todas** las
   respuestas HTML.
2. **Passenger servía código en memoria.** Después de subir `.py` o plantillas,
   los workers siguen con la versión anterior hasta que se reinician.
3. **CSS/JS cacheados.** Los archivos estáticos no tenían versión. Ahora llevan
   `?v={{ STATIC_VERSION }}`.

El **modo offline no estaba activando el problema**: vive solo en el POS
(`bizm_offline_queue_v1`, `bizm_products_cache_v1`) y en el flujo de conteo ciego
del POS. No hay service worker global. Se deja intacto; lo único nuevo es que
el HTML ya no se guarda en caché.

## Pasos en el servidor (después de subir los archivos)

Desde el terminal de CPanel, en la carpeta de la app:

```bash
python manage.py check
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py touch_restart     # equivale a: touch tmp/restart.txt
```

Cada vez que subas **CSS/JS/imágenes nuevos**, sube el valor de
`STATIC_VERSION` en `system_erp/settings.py` (por ejemplo `20261215-2`) y vuelve
a correr `collectstatic` + `touch_restart`. Si no cambias ese valor, el
navegador puede seguir pidiendo la copia antigua.

Si tras el despliegue sigues viendo datos viejos, haz **Ctrl+F5** una sola vez
para descartar la caché local del navegador.

## Turnos: cierre forzado y borrado

En `Arqueos → Revisar turno` (`/turnos/<id>/revisar/`) hay dos acciones nuevas:

- **Forzar cierre**: cierra el turno aunque falten arqueo, conteos o decisiones.
  Marca el arqueo declarado como confirmado y cierra los conteos abiertos
  (`aceptado`, sin ajustar inventario), dejando constancia de quién forzó.
- **Eliminar turno** (solo cuando ya está cerrado): borra el turno con su arqueo
  y conteos. Las ventas y gastos siguen en el historial con `turno = NULL`.

## Borrar un empleado con registros

`Empleados → Eliminar` ahora **sí borra** al empleado y a su usuario aunque
tenga ventas, turnos, gastos, deudas, abonos o donaciones. Antes de borrar,
cada registro guarda el nombre del empleado en un campo `*_nombre` y su FK
queda en `NULL`. Por eso el historial sigue mostrando el nombre.

La migración `0035_empleado_borrado_snapshot_nombre` hace lo mismo con los
registros que ya existían antes del cambio.

Si `0035` falló a medias en MySQL (columnas ya creadas, "Duplicate column
name"), marcarla como aplicada y poblar los nombres a mano:

```bash
python manage.py migrate core 0035 --fake
python manage.py backfill_nombres_empleado
python manage.py migrate
```

## Arqueos: esperado sincronizado

- Cada vez que cambia una venta, gasto o abono, se recalcula automáticamente
  la foto del esperado del arqueo (si está en borrador/declarado).
- Si el arqueo ya estaba confirmado, se marca como **desincronizado** y sale
  un aviso en `Arqueos`.
- En `Revisar turno`, si el esperado guardado difiere del real aparece un
  bloque rojo con la diferencia y un botón **Actualizar esperado**. El
  confirmar queda bloqueado hasta corregirlo.
- Auditoría día por día en producción:

```bash
python manage.py auditar_arqueos --desde 2026-12-01 --hasta 2026-12-20
python manage.py auditar_arqueos --solo-transferencia
```

## IPB: stocks negativos

Causa: un `stock_inicial` negativo se congelaba y se arrastraba a los días
siguientes. Ahora cualquier día abierto con negativo se reancla desde la
existencia real. Para corregir el histórico (incluidos días cerrados):

```bash
python manage.py reparar_ipb_negativos            # simula, no escribe
python manage.py reparar_ipb_negativos --apply    # aplica
python manage.py reparar_ipb_negativos --apply --producto PRD-0060
```

## Ganancias diarias y bono

Menú **Finanzas → Ganancias**: ventas, efectivo/transferencia, costo,
ganancia bruta/neta, gastos, margen y ticket promedio por día, más el estudio
del bono. La regla es **1% de las ventas del día de cada cajera cuando
superan 200.000** (configurable con `BONO_VENTAS_UMBRAL` y
`BONO_VENTAS_PORCENTAJE`).

**Criterio de devengado:** las deudas de PRODUCTO se contabilizan como venta
y utilidad el día que se entregan ( `Deuda.monto − cantidad_base ×
costo_unitario_base` ). Los abonos posteriores se muestran como «cobranzas»
pero **no vuelven a sumar utilidad**. Las deudas de DINERO no son venta.
El bono incluye las ventas fiadas registradas por cada cajera.

```bash
python manage.py actualizar_ganancias                 # hoy
python manage.py actualizar_ganancias --dias 30       # últimos 30 días
python manage.py actualizar_ganancias --fecha 2026-12-20
```

## Temáticas festivas automáticas (store, POS y administración)

`core/temas.py` calcula por **fecha local** el tema vigente y lo publica en
todas las plantillas (`html[data-festivo]`). Los estilos normales viven en
`static/css/store.css` y `static/css/styles.css`; los festivos son capas
independientes en `static/css/festivos.css` y `static/js/festivo-pos.js`.

- **Navidad 2026:** del 01/12/2026 al **03/01/2027** inclusive. El 04/01/2027
  el sitio vuelve al tema normal (no navideño ni de Halloween), sin archivos
  que borrar ni plantillas que editar.
- Calendario automático para años siguientes: Halloween, Día de Muertos,
  Acción de Gracias, Carnaval, Semana Santa, San Valentín, Día de las Madres,
  Día de los Padres y Día del Niño. Fuera de esos rangos, tema normal.

Tras subir cambios: `python manage.py collectstatic --clear --noinput` +
`python manage.py touch_restart`.

## Recepción obligatoria al abrir turno

Al abrir un turno se crea automáticamente un conteo de recepción pendiente.
La cajera **no puede entrar al POS ni vender** hasta declarar físicamente los
productos ( conteo a ciegas, sin ver el stock del sistema ). El administrador
consulta y verifica el conteo en **Recepciones** del menú lateral, donde ve
lo declarado frente al stock del sistema y puede marcarlo conforme o con
diferencias.

## Fondo del proveedor

En **Configuración → Tienda** se fija la **Categoría del fondo del proveedor**.
El 100% de las ventas de esa categoría se acumula en el fondo (las ventas
siguen contando normalmente en Ganancias). Desde el botón **Fondo del proveedor**
del Dashboard se consulta el saldo y se registran retiros para pagarle.
El saldo se calcula en vivo: ventas no canceladas de la categoría − retiros.
