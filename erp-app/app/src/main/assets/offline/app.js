/* ============================================================
   POS de emergencia offline · Donde Claudia
   Lógica completa en JavaScript ES5 (compatible con WebView Android API 21+).
   Sin fetch/XHR: el catálogo llega por <script> (catalogo.js) y la
   sincronización usa el puente Java window.PosOfflineBridge.
   Persistencia: localStorage con prefijo bizm_emerg_.
   ============================================================ */
(function () {
  'use strict';

  var PREF = 'bizm_emerg_';
  var K_TURNO = 'turno';
  var K_COLA = 'cola';
  var K_CATALOGO = 'catalogo';
  var K_DEUDORES = 'deudores';
  var K_ULTIMA_SYNC = 'ultima_sync';
  var K_CARRITO = 'carrito';
  var K_TURNO_SEQ = 'turno_seq';
  var K_ULTIMA_CAJERA = 'ultima_cajera';

  var SYNC_INTERVAL_MS = 20000;
  var REDIRECT_DELAY_MS = 2000;

  var RUTA_CATALOGO = '/pos/catalogo/';
  var RUTA_DEUDORES = '/pos/deudores/';
  var RUTA_SYNC = '/pos/offline/sync/';

  /* ---------- Almacenamiento local (prefijo bizm_emerg_) ---------- */
  var storageOk = false;
  var memStore = {};
  try {
    var testKey = PREF + '__test';
    window.localStorage.setItem(testKey, '1');
    window.localStorage.removeItem(testKey);
    storageOk = true;
  } catch (e) {
    storageOk = false;
  }

  function lsGet(clave, porDefecto) {
    var raw = null;
    try {
      if (storageOk) {
        raw = window.localStorage.getItem(PREF + clave);
      } else {
        raw = memStore.hasOwnProperty(clave) ? memStore[clave] : null;
      }
    } catch (e) {
      raw = memStore.hasOwnProperty(clave) ? memStore[clave] : null;
    }
    if (raw === null || raw === undefined) return porDefecto;
    try {
      return JSON.parse(raw);
    } catch (e2) {
      return porDefecto;
    }
  }

  function lsSet(clave, valor) {
    var raw;
    try {
      raw = JSON.stringify(valor);
    } catch (e) {
      return false;
    }
    memStore[clave] = raw;
    if (!storageOk) return false;
    try {
      window.localStorage.setItem(PREF + clave, raw);
      return true;
    } catch (e2) {
      return false;
    }
  }

  /* ---------- Utilidades generales ---------- */
  function $(id) { return document.getElementById(id); }

  function esArray(v) {
    return Object.prototype.toString.call(v) === '[object Array]';
  }

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function norm(s) {
    var t = String(s === null || s === undefined ? '' : s);
    try {
      if (typeof t.normalize === 'function') {
        t = t.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
      }
    } catch (e) { /* nada */ }
    return t.toLowerCase();
  }

  function num(v, porDefecto) {
    var n = parseFloat(String(v === null || v === undefined ? '' : v).replace(',', '.'));
    if (n !== n || n === Infinity || n === -Infinity) {
      return porDefecto === undefined ? 0 : porDefecto;
    }
    return n;
  }

  function round3(v) {
    return Math.round((Number(v) || 0) * 1000) / 1000;
  }

  function fmtMoney(n) {
    return '$' + Math.round(Number(n) || 0);
  }

  // El servidor redondea el precio unitario a pesos enteros antes de multiplicar.
  function subtotalLinea(precio, cantidad) {
    var unitario = Math.round(num(precio, 0));
    return Math.round(unitario * num(cantidad, 0));
  }

  function valorRecortado(id) {
    var el = $(id);
    return el ? String(el.value || '').replace(/^\s+|\s+$/g, '') : '';
  }

  function fechaMs(iso) {
    var d = parseFecha(iso);
    return d ? d.getTime() : null;
  }

  function fmtCantidad(n) {
    var v = round3(num(n, 0));
    var s = String(v);
    if (s.indexOf('.') >= 0) s = s.replace(/\.?0+$/, '');
    return s === '' || s === '-0' ? '0' : s;
  }

  function pad2(n) {
    n = Math.floor(Number(n) || 0);
    return n < 10 ? '0' + n : String(n);
  }

  function parseFecha(iso) {
    if (iso instanceof Date) return iso;
    var d = new Date(String(iso || ''));
    if (d.getTime() !== d.getTime()) return null;
    return d;
  }

  function fmtFechaHora(iso, conSegundos) {
    var d = parseFecha(iso);
    if (!d) return iso ? String(iso) : '—';
    var s = pad2(d.getDate()) + '/' + pad2(d.getMonth() + 1) + '/' + d.getFullYear() + ' ' +
      pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    if (conSegundos) s += ':' + pad2(d.getSeconds());
    return s;
  }

  function fmtHora(iso) {
    var d = parseFecha(iso);
    if (!d) return '—';
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function ahoraISO() { return new Date().toISOString(); }

  function iniciales(nombre) {
    var partes = String(nombre || 'P').replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '').split(' ');
    var out = '';
    for (var i = 0; i < partes.length && i < 2; i++) {
      if (partes[i]) out += partes[i].charAt(0);
    }
    return (out || 'P').toUpperCase();
  }

  function nuevoOfflineId() {
    var id;
    var intentos = 0;
    do {
      id = 'OFF-' + Date.now() + '-' + Math.random().toString(36).slice(2, 7);
      intentos++;
    } while (existeOfflineId(id) && intentos < 10);
    return id;
  }

  function existeOfflineId(id) {
    for (var i = 0; i < state.cola.length; i++) {
      if (String(state.cola[i].offline_id) === String(id)) return true;
    }
    return false;
  }

  /* ---------- Estado en memoria ---------- */
  var state = {
    turno: null,
    cola: [],
    catalogo: { productos: [], categorias: [] },
    deudores: [],
    filtro: { texto: '', categoria: '' },
    card: {},
    carrito: [],
    pago: { campo: 'efectivo', efectivo: '0', transferencia: '0' },
    cobroTab: 'efectivo',
    fiado: { modo: 'existente', deudorId: null, busqueda: '' },
    ticket: null,
    info: {},
    ultimaSync: null,
    bridgeOk: null,
    syncState: { syncing: false, error: null, mensaje: null },
    redirectTimer: null,
    inicializado: false
  };

  /* ---------- Puente Java (window.PosOfflineBridge) ---------- */
  function getBridge() {
    try {
      if (window.PosOfflineBridge && typeof window.PosOfflineBridge.ping === 'function') {
        return window.PosOfflineBridge;
      }
      if (window.bridge && typeof window.bridge.ping === 'function') {
        return window.bridge;
      }
    } catch (e) { /* nada */ }
    return null;
  }

  function bridgeDisponible() { return !!getBridge(); }

  function bridgePing() {
    var br = getBridge();
    if (!br) return '';
    try {
      var r = br.ping();
      return r === null || r === undefined ? '' : String(r);
    } catch (e) {
      return '';
    }
  }

  function bridgeGetJson(ruta) {
    var br = getBridge();
    if (!br || typeof br.getJson !== 'function') return null;
    try {
      return br.getJson(ruta);
    } catch (e) {
      return JSON.stringify({ __error: String(e && e.message ? e.message : e), status: 0 });
    }
  }

  function bridgePostJson(ruta, cuerpo) {
    var br = getBridge();
    if (!br || typeof br.postJson !== 'function') {
      return JSON.stringify({ __error: 'Puente de sincronización no disponible.', status: 0 });
    }
    try {
      return br.postJson(ruta, cuerpo);
    } catch (e) {
      return JSON.stringify({ __error: String(e && e.message ? e.message : e), status: 0 });
    }
  }

  function bridgeIrAlServidor() {
    var br = getBridge();
    if (!br || typeof br.irAlServidor !== 'function') return false;
    try {
      br.irAlServidor();
      return true;
    } catch (e) {
      return false;
    }
  }

  function leerInfoBridge() {
    var br = getBridge();
    if (!br || typeof br.getInfo !== 'function') {
      state.info = {};
      return;
    }
    try {
      var info = JSON.parse(String(br.getInfo() || '{}'));
      state.info = (info && typeof info === 'object' && !info.__error) ? info : {};
    } catch (e) {
      state.info = {};
    }
  }

  /* ---------- Normalización de datos ---------- */
  function normalizarProducto(p) {
    if (!p || p.id === null || p.id === undefined) return null;
    var id = Number(p.id);
    if (id !== id) return null;
    var rawPres = esArray(p.presentaciones) ? p.presentaciones : [];
    var pres = [];
    var i, pr, pid;
    for (i = 0; i < rawPres.length; i++) {
      pr = rawPres[i];
      if (!pr) continue;
      pid = null;
      if (pr.id !== null && pr.id !== undefined && pr.id !== '') {
        pid = Number(pr.id);
        if (pid !== pid) pid = pr.id;
      }
      pres.push({
        id: pid,
        nombre: String(pr.nombre || 'Unidad'),
        factor: num(pr.factor, 1) || 1,
        precio: num(pr.precio, 0),
        es_default: !!pr.es_default
      });
    }
    if (!pres.length) {
      pres.push({ id: null, nombre: 'Unidad', factor: 1, precio: num(p.precio, 0), es_default: true });
    }
    var stock = num(p.stock, 0);
    var catId = null;
    if (p.categoria_id !== null && p.categoria_id !== undefined && p.categoria_id !== '') {
      catId = Number(p.categoria_id);
      if (catId !== catId) catId = p.categoria_id;
    }
    return {
      id: id,
      codigo: String(p.codigo || ''),
      codigo_barras: String(p.codigo_barras || ''),
      nombre: String(p.nombre || ''),
      precio: num(p.precio, 0),
      stock: stock,
      stock_display: (p.stock_display !== null && p.stock_display !== undefined && p.stock_display !== '') ? String(p.stock_display) : fmtCantidad(stock),
      unidad: String(p.unidad || ''),
      permite_decimal: !!p.permite_decimal,
      categoria: String(p.categoria || ''),
      categoria_id: catId,
      presentaciones: pres
    };
  }

  function normalizarCatalogo(raw) {
    var productos = [];
    var cats = [];
    var vistos = {};
    var rawP = (raw && esArray(raw.productos)) ? raw.productos : [];
    var i, j, p, c, id, nombre, key;

    for (i = 0; i < rawP.length; i++) {
      p = normalizarProducto(rawP[i]);
      if (p) productos.push(p);
    }

    var rawC = (raw && esArray(raw.categorias)) ? raw.categorias : [];
    for (i = 0; i < rawC.length; i++) {
      c = rawC[i];
      id = null;
      nombre = '';
      if (typeof c === 'string') {
        nombre = c;
      } else if (c && typeof c === 'object') {
        if (c.id !== null && c.id !== undefined && c.id !== '') id = c.id;
        nombre = String(c.nombre || '');
      }
      nombre = nombre.replace(/^\s+|\s+$/g, '');
      if (!nombre && id === null) continue;
      key = (id !== null) ? ('id:' + id) : ('nom:' + norm(nombre));
      if (vistos[key]) continue;
      vistos[key] = true;
      cats.push({ id: id, nombre: nombre || ('Categoría ' + id), key: key });
    }

    // Categorías presentes en productos que no vinieran en la lista.
    for (i = 0; i < productos.length; i++) {
      p = productos[i];
      if (!p.categoria && p.categoria_id === null) continue;
      key = (p.categoria_id !== null) ? ('id:' + p.categoria_id) : ('nom:' + norm(p.categoria));
      if (vistos[key]) continue;
      vistos[key] = true;
      cats.push({ id: p.categoria_id, nombre: p.categoria || 'Sin categoría', key: key });
    }

    // Orden alfabético de categorías
    cats.sort(function (a, b) {
      var na = norm(a.nombre), nb = norm(b.nombre);
      return na < nb ? -1 : (na > nb ? 1 : 0);
    });

    return { productos: productos, categorias: cats };
  }

  function normalizarDeudor(d) {
    if (!d || d.id === null || d.id === undefined) return null;
    var id = Number(d.id);
    if (id !== id) return null;
    var nombre = String(d.nombre || '').replace(/^\s+|\s+$/g, '');
    var apellido = String(d.apellido || '').replace(/^\s+|\s+$/g, '');
    var alias = String(d.alias || '').replace(/^\s+|\s+$/g, '');
    var completo = String(d.nombre_completo || ((nombre + ' ' + apellido).replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '')));
    var display = String(d.nombre_display || '').replace(/^\s+|\s+$/g, '');
    if (!display) {
      display = completo || nombre;
      if (alias) display += ' (' + alias + ')';
    }
    return {
      id: id,
      nombre: nombre,
      apellido: apellido,
      alias: alias,
      nombre_completo: completo,
      nombre_display: display || ('Deudor #' + id),
      ci: String(d.ci || ''),
      telefono: String(d.telefono || ''),
      es_vip: !!d.es_vip,
      saldo: num(d.saldo, 0)
    };
  }

  function normalizarDeudores(arr) {
    var out = [];
    if (!esArray(arr)) return out;
    for (var i = 0; i < arr.length; i++) {
      var d = normalizarDeudor(arr[i]);
      if (d) out.push(d);
    }
    return out;
  }

  function normalizarLineaCarrito(it) {
    if (!it || it.producto_id === null || it.producto_id === undefined) return null;
    var pid = Number(it.producto_id);
    if (pid !== pid) return null;
    var presId = null;
    if (it.presentacion_id !== null && it.presentacion_id !== undefined && it.presentacion_id !== '') {
      presId = Number(it.presentacion_id);
      if (presId !== presId) presId = it.presentacion_id;
    }
    var cant = round3(num(it.cantidad, 0));
    if (cant <= 0) return null;
    return {
      key: pid + '|' + (presId === null ? 'd' : presId),
      producto_id: pid,
      nombre: String(it.nombre || ''),
      codigo: String(it.codigo || ''),
      presentacion_id: presId,
      presentacion_nombre: String(it.presentacion_nombre || ''),
      factor: num(it.factor, 1) || 1,
      precio: num(it.precio, 0),
      cantidad: cant,
      unidad: String(it.unidad || ''),
      permite_decimal: !!it.permite_decimal
    };
  }

  function cargarCarritoGuardado(arr) {
    var out = [];
    if (!esArray(arr)) return out;
    for (var i = 0; i < arr.length; i++) {
      var l = normalizarLineaCarrito(arr[i]);
      if (l) out.push(l);
    }
    return out;
  }

  function cargarColaGuardada(arr) {
    var out = [];
    if (!esArray(arr)) return out;
    for (var i = 0; i < arr.length; i++) {
      var v = arr[i];
      if (v && typeof v === 'object' && v.offline_id) out.push(v);
    }
    return out;
  }

  function cargarEstadoInicial() {
    // Turno local activo
    var t = lsGet(K_TURNO, null);
    if (t && typeof t === 'object' && t.numero && t.cajera) {
      state.turno = {
        numero: String(t.numero),
        cajera: String(t.cajera),
        abierto_en: String(t.abierto_en || ahoraISO())
      };
    } else {
      state.turno = null;
    }

    // Cola de ventas pendientes
    state.cola = cargarColaGuardada(lsGet(K_COLA, []));

    // Catálogo: snapshot embebido (catalogo.js) y, si es más reciente, la caché de la última sync
    var inicial = (window.CATALOGO_INICIAL && typeof window.CATALOGO_INICIAL === 'object') ? window.CATALOGO_INICIAL : {};
    state.catalogo = normalizarCatalogo(inicial);
    var msInicial = fechaMs(inicial.generado_en);
    var cacheCat = lsGet(K_CATALOGO, null);
    if (cacheCat && esArray(cacheCat.productos) && cacheCat.productos.length) {
      var msCacheCat = fechaMs(cacheCat.actualizado_en || cacheCat.generado_en);
      if (msInicial === null || msCacheCat === null || msCacheCat >= msInicial) {
        state.catalogo = normalizarCatalogo(cacheCat);
      }
    }

    // Deudores: snapshot embebido y, si es más reciente, la caché de la última sync
    state.deudores = normalizarDeudores(esArray(inicial.deudores) ? inicial.deudores : []);
    var cacheDeu = lsGet(K_DEUDORES, null);
    var arrDeu = null;
    var msCacheDeu = null;
    if (cacheDeu && esArray(cacheDeu.deudores)) {
      arrDeu = cacheDeu.deudores;
      msCacheDeu = fechaMs(cacheDeu.actualizado_en || cacheDeu.generado_en);
    } else if (esArray(cacheDeu)) {
      arrDeu = cacheDeu;
    }
    if (arrDeu && (msInicial === null || msCacheDeu === null || msCacheDeu >= msInicial)) {
      state.deudores = normalizarDeudores(arrDeu);
    }

    // Última sincronización
    var us = lsGet(K_ULTIMA_SYNC, null);
    state.ultimaSync = (typeof us === 'string' && us) ? us : null;

    // Carrito guardado
    state.carrito = cargarCarritoGuardado(lsGet(K_CARRITO, []));

    // Filtro de categoría: si ya no existe, limpiar
    if (state.filtro.categoria && !buscarCategoria(state.filtro.categoria)) {
      state.filtro.categoria = '';
    }
  }

  /* ---------- Guardado / búsquedas de estado ---------- */
  function guardarCola() { lsSet(K_COLA, state.cola); }
  function guardarCarrito() { lsSet(K_CARRITO, state.carrito); }
  function guardarTurno() { lsSet(K_TURNO, state.turno); }

  function buscarCategoria(key) {
    for (var i = 0; i < state.catalogo.categorias.length; i++) {
      if (state.catalogo.categorias[i].key === key) return state.catalogo.categorias[i];
    }
    return null;
  }

  function buscarProducto(id) {
    var arr = state.catalogo.productos;
    for (var i = 0; i < arr.length; i++) {
      if (String(arr[i].id) === String(id)) return arr[i];
    }
    return null;
  }

  function buscarDeudor(id) {
    for (var i = 0; i < state.deudores.length; i++) {
      if (String(state.deudores[i].id) === String(id)) return state.deudores[i];
    }
    return null;
  }

  function presDefault(p) {
    if (!p || !p.presentaciones || !p.presentaciones.length) return null;
    for (var i = 0; i < p.presentaciones.length; i++) {
      if (p.presentaciones[i].es_default) return p.presentaciones[i];
    }
    return p.presentaciones[0];
  }

  function buscarPres(p, presId) {
    if (!p || !p.presentaciones || !p.presentaciones.length) return null;
    if (presId === null || presId === undefined || presId === '') {
      // Buscar presentación sin id (Unidad)
      for (var j = 0; j < p.presentaciones.length; j++) {
        if (p.presentaciones[j].id === null || p.presentaciones[j].id === undefined) return p.presentaciones[j];
      }
      return null;
    }
    for (var i = 0; i < p.presentaciones.length; i++) {
      if (String(p.presentaciones[i].id) === String(presId)) return p.presentaciones[i];
    }
    return null;
  }

  function claveLinea(pid, presId) {
    return String(pid) + '|' + (presId === null || presId === undefined || presId === '' ? 'd' : String(presId));
  }

  /* ---------- Banner de emergencia ---------- */
  function actualizarAvisoBridgeGate() {
    var el = $('gateAvisoBridge');
    if (!el) return;
    if (!bridgeDisponible()) {
      el.className = 'gate-note bridge-off';
      el.textContent = 'Sincronización no disponible: esta página se está abriendo fuera de la app Android. Todo lo demás funciona localmente en este navegador.';
    } else {
      el.className = 'gate-note';
      el.textContent = 'Sincronización automática cada 20 segundos cuando el servidor esté disponible.';
    }
  }

  function actualizarBotonesSync() {
    var sync = !!(state.syncState && state.syncState.syncing);
    var b1 = $('btnSyncBanner');
    if (b1) {
      b1.disabled = sync;
      b1.textContent = sync ? '⏳ Sincronizando…' : '🔄 Sincronizar ahora';
    }
    var b2 = $('btnSyncCola');
    if (b2) {
      b2.disabled = sync;
      b2.textContent = sync ? '⏳ Sincronizando…' : '🔄 Sincronizar ahora';
    }
  }

  function actualizarBanner() {
    var n = state.cola.length;
    var txtPend = n === 0
      ? 'Sin ventas pendientes'
      : (n + ' venta' + (n === 1 ? '' : 's') + ' pendiente' + (n === 1 ? '' : 's'));
    var elP = $('bannerPendientes');
    if (elP) elP.textContent = txtPend;
    var elC = $('bannerColaCount');
    if (elC) elC.textContent = String(n);
    var elU = $('bannerUltimaSync');
    if (elU) {
      elU.textContent = 'Última sincronización: ' + (state.ultimaSync ? fmtFechaHora(state.ultimaSync, true) : 'nunca');
    }
    var elB = $('bannerBridge');
    if (elB) {
      var cls = 'emerg-chip emerg-chip-soft';
      var txt = 'Comprobando conexión…';
      if (!bridgeDisponible()) {
        txt = 'Navegador: sincronización deshabilitada';
      } else if (state.syncState.syncing) {
        txt = 'Sincronizando ventas…';
      } else if (state.syncState.error) {
        cls = 'emerg-chip emerg-chip-error';
        txt = '⚠️ ' + state.syncState.error;
      } else if (state.bridgeOk === 'backup') {
        cls = 'emerg-chip emerg-chip-soft';
        txt = '⚠️ Principal caído · respaldo en solo lectura · ventas en cola';
      } else if (state.syncState.mensaje) {
        cls = 'emerg-chip emerg-chip-ok';
        txt = '✓ ' + state.syncState.mensaje;
      } else if (state.bridgeOk === true) {
        cls = 'emerg-chip emerg-chip-ok';
        txt = 'Servidor disponible';
      } else if (state.bridgeOk === false) {
        cls = 'emerg-chip emerg-chip-soft';
        txt = 'Sin conexión con el servidor';
      }
      elB.className = cls;
      elB.textContent = txt;
    }
    actualizarBotonesSync();
  }

  /* ---------- Turno local ---------- */
  function proximoNumeroTurno() {
    var d = new Date();
    var fechaKey = String(d.getFullYear()) + pad2(d.getMonth() + 1) + pad2(d.getDate());
    var seq = lsGet(K_TURNO_SEQ, {});
    var actual = (seq && typeof seq === 'object' && seq[fechaKey]) ? Number(seq[fechaKey]) : 0;
    if (!(actual > 0)) actual = 0;
    return {
      fechaKey: fechaKey,
      siguiente: actual + 1,
      numero: 'T-' + fechaKey + '-' + (actual + 1)
    };
  }

  function consumirNumeroTurno() {
    var r = proximoNumeroTurno();
    var limpio = {};
    limpio[r.fechaKey] = r.siguiente;
    lsSet(K_TURNO_SEQ, limpio);
    return r.numero;
  }

  function mostrarGate() {
    var gate = $('turnoGate');
    var app = $('appMain');
    if (app) app.className = 'app hidden';
    if (gate) gate.className = 'gate';
    var inp = $('inputCajera');
    if (inp) {
      var pref = '';
      if (state.info && (state.info.cajera || state.info.usuario)) {
        pref = String(state.info.cajera || state.info.usuario);
      } else {
        var prev = lsGet(K_ULTIMA_CAJERA, '');
        pref = prev ? String(prev) : '';
      }
      inp.value = pref.replace(/^\s+|\s+$/g, '');
    }
    var preview = $('turnoNumeroPreview');
    if (preview) preview.textContent = proximoNumeroTurno().numero;
    actualizarAvisoBridgeGate();
    actualizarBanner();
  }

  function renderTurnoInfo() {
    var t = state.turno;
    var elN = $('turnoInfoNumero');
    if (elN) elN.textContent = t ? t.numero : '—';
    var elC = $('turnoInfoCajera');
    if (elC) elC.textContent = t ? ('· ' + t.cajera) : '';
    var elA = $('turnoInfoAbierto');
    if (elA) elA.textContent = t ? ('Abierto: ' + fmtFechaHora(t.abierto_en)) : '';
  }

  function mostrarApp() {
    var gate = $('turnoGate');
    var app = $('appMain');
    if (gate) gate.className = 'gate hidden';
    if (app) app.className = 'app';
    renderTurnoInfo();
    renderChips();
    renderCatalog();
    renderCart();
    actualizarBanner();
  }

  function abrirTurno(e) {
    if (e && e.preventDefault) e.preventDefault();
    var inp = $('inputCajera');
    var cajera = inp ? String(inp.value || '').replace(/^\s+|\s+$/g, '') : '';
    if (!cajera) {
      toast('Escribe el nombre de la cajera o cajero para abrir el turno.', 'warn');
      if (inp) inp.focus();
      return;
    }
    if (state.turno) {
      mostrarApp();
      return;
    }
    var numero = consumirNumeroTurno();
    state.turno = {
      numero: numero,
      cajera: cajera,
      abierto_en: ahoraISO()
    };
    guardarTurno();
    lsSet(K_ULTIMA_CAJERA, cajera);
    state.carrito = [];
    guardarCarrito();
    mostrarApp();
    toast('Turno local abierto: ' + numero, 'success');
    setTimeout(cicloAutoSync, 600);
  }

  function cerrarTurno() {
    if (state.cola.length > 0) {
      var n = state.cola.length;
      toast('No se puede cerrar el turno: hay ' + n + ' venta' + (n === 1 ? '' : 's') + ' pendiente' + (n === 1 ? '' : 's') + ' de sincronizar.', 'error', 4500);
      return;
    }
    var msg = '¿Cerrar el turno local ' + (state.turno ? state.turno.numero : '') + '?';
    if (state.carrito.length > 0) {
      msg += ' Se descartará el carrito actual (' + state.carrito.length + ' producto' + (state.carrito.length === 1 ? '' : 's') + ').';
    }
    if (!window.confirm(msg)) return;
    cancelarVueltaAlServidor();
    if (state.turno) lsSet(K_ULTIMA_CAJERA, state.turno.cajera);
    state.turno = null;
    guardarTurno();
    state.carrito = [];
    guardarCarrito();
    state.filtro.texto = '';
    state.filtro.categoria = '';
    var inpBuscar = $('inputBuscar');
    if (inpBuscar) inpBuscar.value = '';
    mostrarGate();
    toast('Turno local cerrado.', 'info');
  }

  /* ---------- Catálogo: chips, tarjetas y acciones ---------- */
  function productoCoincideCategoria(p, cat) {
    if (!cat) return true;
    if (cat.id !== null && cat.id !== undefined && p.categoria_id !== null && p.categoria_id !== undefined) {
      return String(p.categoria_id) === String(cat.id);
    }
    return norm(p.categoria) === norm(cat.nombre);
  }

  function productoCoincideTexto(p, q) {
    if (!q) return true;
    if (norm(p.nombre).indexOf(q) >= 0) return true;
    if (p.codigo && norm(p.codigo).indexOf(q) >= 0) return true;
    if (p.codigo_barras && norm(p.codigo_barras).indexOf(q) >= 0) return true;
    return false;
  }

  function renderChips() {
    var cont = $('chipsCategorias');
    if (!cont) return;
    var cats = state.catalogo.categorias;
    var html = '<button type="button" class="chip' + (state.filtro.categoria === '' ? ' active' : '') + '" data-cat="">Todas</button>';
    for (var i = 0; i < cats.length; i++) {
      var c = cats[i];
      html += '<button type="button" class="chip' + (state.filtro.categoria === c.key ? ' active' : '') + '" data-cat="' + esc(c.key) + '">' + esc(c.nombre) + '</button>';
    }
    cont.innerHTML = html;
  }

  function estadoCard(p) {
    var k = String(p.id);
    var st = state.card[k];
    if (!st) {
      st = { presId: null, qty: 1 };
      var d0 = presDefault(p);
      st.presId = d0 ? d0.id : null;
      state.card[k] = st;
    }
    if (!buscarPres(p, st.presId)) {
      var d = presDefault(p);
      st.presId = d ? d.id : null;
      if (!buscarPres(p, st.presId) && p.presentaciones.length) {
        st.presId = p.presentaciones[0].id;
      }
    }
    if (!(num(st.qty, 0) > 0)) st.qty = 1;
    return st;
  }

  function lineaEnCarrito(pid, presId) {
    var key = claveLinea(pid, presId);
    for (var i = 0; i < state.carrito.length; i++) {
      if (state.carrito[i].key === key) return true;
    }
    return false;
  }

  function htmlProductCard(p) {
    var st = estadoCard(p);
    var pres = buscarPres(p, st.presId) || presDefault(p);
    var precio = pres ? pres.precio : p.precio;
    var tieneMulti = p.presentaciones.length > 1;
    var enCarrito = lineaEnCarrito(p.id, pres ? pres.id : null);
    var html = '<div class="product-card' + (enCarrito ? ' card-added' : '') + '" data-pid="' + esc(p.id) + '">';

    html += '<div class="pc-top"><div class="pc-avatar">' + esc(iniciales(p.nombre)) + '</div>';
    html += '<div class="pc-titles"><div class="pc-name">' + esc(p.nombre) + '</div>';
    var codigos = [];
    if (p.codigo) codigos.push(p.codigo);
    if (p.codigo_barras) codigos.push(p.codigo_barras);
    html += '<div class="pc-code">' + esc(codigos.length ? codigos.join(' · ') : 'Sin código') + '</div>';
    html += '</div></div>';

    html += '<div class="pc-price-row"><div><span class="pc-price">' + fmtMoney(precio) + '</span>';
    if (p.unidad) html += '<span class="pc-unit">/ ' + esc(p.unidad) + '</span>';
    html += '</div></div>';

    html += '<div class="pc-stock">Stock ref.: <strong>' + esc(p.stock_display) + '</strong> ' + esc(p.unidad) + '</div>';

    if (tieneMulti) {
      html += '<div class="pc-pres"><select class="input pres-select" data-role="card-pres" data-id="' + esc(p.id) + '" aria-label="Presentación de ' + esc(p.nombre) + '">';
      for (var i = 0; i < p.presentaciones.length; i++) {
        var pr = p.presentaciones[i];
        var valPr = (pr.id === null || pr.id === undefined) ? '' : String(pr.id);
        var selPr = (pr.id === null || pr.id === undefined) ? '' : String(pr.id);
        var curPr = (st.presId === null || st.presId === undefined) ? '' : String(st.presId);
        html += '<option value="' + esc(valPr) + '"' + (selPr === curPr ? ' selected' : '') + '>' +
          esc(pr.nombre) + ' · ' + fmtMoney(pr.precio) + '</option>';
      }
      html += '</select></div>';
    }

    html += '<div class="pc-controls"><span class="stepper">';
    html += '<button type="button" class="step-btn" data-action="card-menos" data-id="' + esc(p.id) + '" aria-label="Disminuir cantidad">−</button>';
    html += '<span class="step-qty">' + esc(fmtCantidad(st.qty)) + '</span>';
    html += '<button type="button" class="step-btn" data-action="card-mas" data-id="' + esc(p.id) + '" aria-label="Aumentar cantidad">+</button>';
    html += '</span>';
    html += '<button type="button" class="pc-add" data-action="card-agregar" data-id="' + esc(p.id) + '">Agregar</button>';
    html += '</div></div>';
    return html;
  }

  function renderCatalog() {
    var grid = $('catalogoGrid');
    if (!grid) return;
    var scroll = grid.scrollTop;
    var q = norm(state.filtro.texto).replace(/^\s+|\s+$/g, '');
    var cat = state.filtro.categoria ? buscarCategoria(state.filtro.categoria) : null;
    if (state.filtro.categoria && !cat) {
      state.filtro.categoria = '';
      renderChips();
    }
    var productos = state.catalogo.productos;
    var html = '';
    var visibles = 0;
    for (var i = 0; i < productos.length; i++) {
      var p = productos[i];
      if (!productoCoincideCategoria(p, cat)) continue;
      if (!productoCoincideTexto(p, q)) continue;
      visibles++;
      html += htmlProductCard(p);
    }
    grid.innerHTML = html;
    var vacio = $('catalogoVacio');
    if (vacio) {
      vacio.className = visibles ? 'empty hidden' : 'empty';
      if (!visibles) {
        if (!productos.length) {
          vacio.textContent = 'El catálogo local está vacío. Conéctate al servidor para actualizarlo.';
        } else {
          vacio.textContent = 'No se encontraron productos con ese filtro.';
        }
      }
    }
    try { grid.scrollTop = scroll; } catch (e) { /* nada */ }
  }

  function cardCambiarQty(pid, delta) {
    var p = buscarProducto(pid);
    if (!p) return;
    var st = estadoCard(p);
    var paso = p.permite_decimal ? 0.5 : 1;
    var nueva = round3(num(st.qty, 1) + delta * paso);
    if (!p.permite_decimal) nueva = Math.round(nueva);
    if (nueva < paso) nueva = paso;
    st.qty = nueva;
    renderCatalog();
  }

  function cardCambiarPres(pid, valor) {
    var p = buscarProducto(pid);
    if (!p) return;
    var st = estadoCard(p);
    var presId;
    if (valor === '' || valor === null || valor === undefined) {
      presId = null;
    } else {
      var n = Number(valor);
      presId = (n === n) ? n : valor;
    }
    st.presId = presId;
    renderCatalog();
  }

  function agregarAlCarrito(p, pres, cantidad) {
    if (!state.turno) {
      toast('Abre un turno local antes de vender.', 'warn');
      return false;
    }
    var presId = pres ? pres.id : null;
    var key = claveLinea(p.id, presId);
    var cant = round3(cantidad);
    if (!(cant > 0)) cant = 1;
    if (!p.permite_decimal) cant = Math.max(1, Math.round(cant));
    for (var i = 0; i < state.carrito.length; i++) {
      if (state.carrito[i].key === key) {
        state.carrito[i].cantidad = round3(state.carrito[i].cantidad + cant);
        return true;
      }
    }
    state.carrito.push({
      key: key,
      producto_id: p.id,
      nombre: p.nombre,
      codigo: p.codigo,
      presentacion_id: presId,
      presentacion_nombre: pres ? pres.nombre : 'Unidad',
      factor: pres ? pres.factor : 1,
      precio: pres ? pres.precio : p.precio,
      cantidad: cant,
      unidad: p.unidad,
      permite_decimal: p.permite_decimal
    });
    return true;
  }

  function cardAgregar(pid) {
    var p = buscarProducto(pid);
    if (!p) {
      toast('Producto no encontrado en el catálogo.', 'warn');
      return;
    }
    var st = estadoCard(p);
    var pres = buscarPres(p, st.presId) || presDefault(p);
    cancelarVueltaAlServidor();
    if (agregarAlCarrito(p, pres, st.qty)) {
      st.qty = 1;
      guardarCarrito();
      renderCatalog();
      renderCart();
    }
  }

  /* ---------- Carrito ---------- */
  function cartTotal() {
    var total = 0;
    for (var i = 0; i < state.carrito.length; i++) {
      total += subtotalLinea(state.carrito[i].precio, state.carrito[i].cantidad);
    }
    return total;
  }

  function snapshotItemsCarrito() {
    var out = [];
    for (var i = 0; i < state.carrito.length; i++) {
      var it = state.carrito[i];
      out.push({
        producto_id: it.producto_id,
        nombre: it.nombre,
        presentacion: it.presentacion_nombre || 'Unidad',
        cantidad: round3(it.cantidad),
        precio: num(it.precio, 0),
        subtotal: subtotalLinea(it.precio, it.cantidad),
        unidad: it.unidad || ''
      });
    }
    return out;
  }

  function resumenCarritoTexto() {
    var partes = [];
    for (var i = 0; i < state.carrito.length; i++) {
      var it = state.carrito[i];
      partes.push(fmtCantidad(it.cantidad) + ' × ' + it.nombre + (it.presentacion_nombre ? ' (' + it.presentacion_nombre + ')' : ''));
    }
    var s = partes.join('; ');
    if (s.length > 180) s = s.slice(0, 177) + '…';
    return s;
  }

  function renderCart() {
    var box = $('cartItems');
    if (!box) return;
    var scroll = box.scrollTop;
    if (!state.carrito.length) {
      box.innerHTML = '<div class="cart-empty"><span class="cart-empty-icon">🛒</span>Carrito vacío.<br>Agrega productos del catálogo.</div>';
    } else {
      var html = '';
      for (var i = 0; i < state.carrito.length; i++) {
        var it = state.carrito[i];
        var p = buscarProducto(it.producto_id);
        var arrPres = p ? p.presentaciones : [];
        var multi = arrPres.length > 1;
        var sub = subtotalLinea(it.precio, it.cantidad);
        html += '<div class="cart-row" data-idx="' + i + '">';
        html += '<div class="cr-top"><div class="cr-name">' + esc(it.nombre) + '</div>' +
          '<button type="button" class="cr-del" data-action="cart-quitar" data-idx="' + i + '" aria-label="Quitar producto">✕</button></div>';
        html += '<div class="cr-meta">' + fmtMoney(it.precio) + ' c/u · ' + esc(it.presentacion_nombre || 'Unidad') +
          (it.unidad ? ' · ' + esc(it.unidad) : '') + '</div>';
        if (multi) {
          html += '<div class="cr-pres"><select class="cr-pres-select" data-role="cart-pres" data-idx="' + i + '" aria-label="Presentación">';
          for (var j = 0; j < arrPres.length; j++) {
            var pr = arrPres[j];
            var vp = (pr.id === null || pr.id === undefined) ? '' : String(pr.id);
            var cp = (it.presentacion_id === null || it.presentacion_id === undefined) ? '' : String(it.presentacion_id);
            html += '<option value="' + esc(vp) + '"' + (vp === cp ? ' selected' : '') + '>' +
              esc(pr.nombre) + ' · ' + fmtMoney(pr.precio) + '</option>';
          }
          html += '</select></div>';
        }
        html += '<div class="cr-bottom"><span class="stepper">';
        html += '<button type="button" class="step-btn" data-action="cart-menos" data-idx="' + i + '" aria-label="Disminuir cantidad">−</button>';
        html += '<input type="text" class="cr-qty-input" data-role="cart-qty" data-idx="' + i + '" inputmode="' +
          (it.permite_decimal ? 'decimal' : 'numeric') + '" value="' + esc(fmtCantidad(it.cantidad)) + '" aria-label="Cantidad">';
        html += '<button type="button" class="step-btn" data-action="cart-mas" data-idx="' + i + '" aria-label="Aumentar cantidad">+</button>';
        html += '</span><span class="cr-sub">' + fmtMoney(sub) + '</span></div>';
        html += '</div>';
      }
      box.innerHTML = html;
    }
    try { box.scrollTop = scroll; } catch (e) { /* nada */ }
    var total = cartTotal();
    var nLineas = state.carrito.length;
    var elCount = $('cartCount');
    if (elCount) elCount.textContent = String(nLineas);
    var elTot = $('cartTotal');
    if (elTot) elTot.textContent = fmtMoney(total);
    var btn = $('btnCobrar');
    if (btn) {
      btn.disabled = nLineas === 0 || !state.turno;
      btn.textContent = nLineas === 0 ? 'Cobrar' : ('Cobrar · ' + fmtMoney(total));
    }
    var btnV = $('btnVaciarCarrito');
    if (btnV) btnV.disabled = nLineas === 0;
    if (modalAbierto('modalCobro')) actualizarPagoUI();
  }

  function cartCambiarQty(idx, delta) {
    var it = state.carrito[idx];
    if (!it) return;
    var paso = it.permite_decimal ? 0.5 : 1;
    var nueva = round3(num(it.cantidad, 0) + delta * paso);
    if (!it.permite_decimal) nueva = Math.round(nueva);
    if (nueva <= 0) {
      state.carrito.splice(idx, 1);
    } else {
      it.cantidad = nueva;
    }
    guardarCarrito();
    renderCatalog();
    renderCart();
  }

  function cartFijarCantidad(idx, raw) {
    var it = state.carrito[idx];
    if (!it) return;
    var txt = String(raw === null || raw === undefined ? '' : raw).replace(',', '.').replace(/[^0-9.]/g, '');
    var v = parseFloat(txt);
    if (txt === '' || v !== v || !(v > 0)) {
      renderCart();
      return;
    }
    v = round3(v);
    if (!it.permite_decimal) v = Math.max(1, Math.round(v));
    if (!(v > 0)) {
      renderCart();
      return;
    }
    it.cantidad = v;
    guardarCarrito();
    renderCatalog();
    renderCart();
  }

  function cartCambiarPres(idx, valor) {
    var it = state.carrito[idx];
    if (!it) return;
    var p = buscarProducto(it.producto_id);
    if (!p) return;
    var presId;
    if (valor === '' || valor === null || valor === undefined) {
      presId = null;
    } else {
      var n = Number(valor);
      presId = (n === n) ? n : valor;
    }
    var pr = buscarPres(p, presId);
    if (!pr) return;
    it.presentacion_id = pr.id;
    it.presentacion_nombre = pr.nombre;
    it.factor = pr.factor;
    it.precio = pr.precio;
    var newKey = claveLinea(it.producto_id, pr.id);
    for (var j = 0; j < state.carrito.length; j++) {
      if (j !== idx && state.carrito[j].key === newKey) {
        state.carrito[j].cantidad = round3(state.carrito[j].cantidad + it.cantidad);
        state.carrito[j].precio = pr.precio;
        state.carrito[j].factor = pr.factor;
        state.carrito[j].presentacion_nombre = pr.nombre;
        state.carrito[j].presentacion_id = pr.id;
        state.carrito.splice(idx, 1);
        guardarCarrito();
        renderCatalog();
        renderCart();
        return;
      }
    }
    it.key = newKey;
    guardarCarrito();
    renderCatalog();
    renderCart();
  }

  function cartQuitar(idx) {
    if (!state.carrito[idx]) return;
    state.carrito.splice(idx, 1);
    guardarCarrito();
    renderCatalog();
    renderCart();
  }

  function cartVaciar() {
    if (!state.carrito.length) return;
    if (!window.confirm('¿Vaciar todo el carrito?')) return;
    state.carrito = [];
    guardarCarrito();
    renderCatalog();
    renderCart();
  }

  /* ---------- Modales ---------- */
  function modalAbierto(id) {
    var m = $(id);
    if (!m) return false;
    return (' ' + m.className + ' ').indexOf(' hidden ') < 0;
  }

  function abrirModal(id) {
    var m = $(id);
    if (!m) return;
    m.className = (' ' + m.className + ' ').replace(/\s+hidden\s+/g, ' ').replace(/^\s+|\s+$/g, '');
  }

  function cerrarModal(id) {
    var m = $(id);
    if (!m) return;
    if ((' ' + m.className + ' ').indexOf(' hidden ') < 0) {
      m.className = (m.className + ' hidden').replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
    }
  }

  /* ---------- Cobro: efectivo / transferencia / mixto ---------- */
  function sanitizarMonto(raw) {
    var s = String(raw === null || raw === undefined ? '' : raw).replace(/[^0-9]/g, '');
    s = s.replace(/^0+(?=\d)/, '');
    if (s.length > 8) s = s.slice(0, 8);
    if (s === '') s = '0';
    return s;
  }

  function setCampoPago(campo) {
    state.pago.campo = campo === 'transferencia' ? 'transferencia' : 'efectivo';
    var fe = $('fieldEfectivo');
    var ft = $('fieldTransferencia');
    if (fe) fe.className = 'pago-field' + (state.pago.campo === 'efectivo' ? ' active' : '');
    if (ft) ft.className = 'pago-field' + (state.pago.campo === 'transferencia' ? ' active' : '');
  }

  function abrirCobro() {
    if (!state.turno) {
      toast('Abre un turno local antes de cobrar.', 'warn');
      return;
    }
    if (!state.carrito.length) {
      toast('El carrito está vacío.', 'warn');
      return;
    }
    cancelarVueltaAlServidor();
    state.pago = { campo: 'efectivo', efectivo: '0', transferencia: '0' };
    state.fiado = { modo: 'existente', deudorId: null, busqueda: '' };
    var ie = $('inputEfectivo');
    if (ie) ie.value = '0';
    var itf = $('inputTransferencia');
    if (itf) itf.value = '0';
    var ib = $('inputBuscarDeudor');
    if (ib) ib.value = '';
    var idsNuevos = ['nuevoDeudorNombre', 'nuevoDeudorAlias', 'nuevoDeudorApellido', 'nuevoDeudorCi'];
    for (var i = 0; i < idsNuevos.length; i++) {
      var el = $(idsNuevos[i]);
      if (el) el.value = '';
    }
    setCampoPago('efectivo');
    setModoFiado('existente');
    renderFiadoList();
    fijarTabCobro('efectivo');
    var ct = $('cobroTotal');
    if (ct) ct.textContent = fmtMoney(cartTotal());
    actualizarPagoUI();
    abrirModal('modalCobro');
  }

  function fijarTabCobro(tab) {
    state.cobroTab = tab === 'fiado' ? 'fiado' : 'efectivo';
    var te = $('tabEfectivo');
    var tf = $('tabFiado');
    if (te) te.className = 'tab' + (state.cobroTab === 'efectivo' ? ' active' : '');
    if (tf) tf.className = 'tab' + (state.cobroTab === 'fiado' ? ' active' : '');
    var pe = $('panelEfectivo');
    var pf = $('panelFiado');
    if (pe) pe.className = 'tab-panel' + (state.cobroTab === 'efectivo' ? '' : ' hidden');
    if (pf) pf.className = 'tab-panel' + (state.cobroTab === 'fiado' ? '' : ' hidden');
    actualizarBotonConfirmar();
  }

  function actualizarBotonConfirmar() {
    var btn = $('btnConfirmarCobro');
    if (!btn) return;
    var total = cartTotal();
    var ok = false;
    var label = 'Confirmar venta';
    if (state.cobroTab === 'fiado') {
      label = 'Registrar venta fiada';
      if (state.fiado.modo === 'nuevo') {
        // El servidor exige nombre y alias para crear un deudor nuevo.
        ok = total > 0 && valorRecortado('nuevoDeudorNombre') !== '' && valorRecortado('nuevoDeudorAlias') !== '';
      } else {
        ok = total > 0 && state.fiado.deudorId !== null && !!buscarDeudor(state.fiado.deudorId);
      }
      if (total > 0) label = 'Registrar venta fiada · ' + fmtMoney(total);
    } else {
      var ef = parseInt(state.pago.efectivo, 10) || 0;
      var tf = parseInt(state.pago.transferencia, 10) || 0;
      ok = total > 0 && (ef + tf) >= total;
      if (total > 0) label = 'Confirmar venta · ' + fmtMoney(total);
    }
    btn.disabled = !ok;
    btn.textContent = label;
  }

  function actualizarPagoUI() {
    var total = cartTotal();
    var ef = parseInt(state.pago.efectivo, 10) || 0;
    var tf = parseInt(state.pago.transferencia, 10) || 0;
    var pagado = ef + tf;
    var dif = pagado - total;
    var cambio = dif > 0 ? dif : 0;
    var falta = dif < 0 ? -dif : 0;

    var ie = $('inputEfectivo');
    if (ie && ie.value !== state.pago.efectivo) ie.value = state.pago.efectivo;
    var itf = $('inputTransferencia');
    if (itf && itf.value !== state.pago.transferencia) itf.value = state.pago.transferencia;

    var ct = $('cobroTotal');
    if (ct) ct.textContent = fmtMoney(total);
    var cp = $('cobroPagado');
    if (cp) cp.textContent = fmtMoney(pagado);
    var cc = $('cobroCambio');
    if (cc) cc.textContent = fmtMoney(cambio);
    var cf = $('cobroFalta');
    if (cf) cf.textContent = fmtMoney(falta);

    var aviso = $('cobroPagoAviso');
    if (aviso) {
      if (total <= 0) {
        aviso.className = 'pago-aviso';
        aviso.textContent = 'El carrito está vacío.';
      } else if (falta > 0) {
        aviso.className = 'pago-aviso aviso-bad';
        aviso.textContent = 'Falta cobrar ' + fmtMoney(falta) + '. Ingresa el monto recibido o usa el teclado.';
      } else if (cambio > 0) {
        aviso.className = 'pago-aviso aviso-ok';
        aviso.textContent = 'Cobro completo. Entregar cambio: ' + fmtMoney(cambio) + '.';
      } else {
        aviso.className = 'pago-aviso aviso-ok';
        aviso.textContent = 'Cobro exacto. Listo para confirmar.';
      }
    }
    actualizarBotonConfirmar();
  }

  function teclaNumpad(key) {
    var campo = state.pago.campo === 'transferencia' ? 'transferencia' : 'efectivo';
    var cur = state.pago[campo] || '0';
    if (key === 'clear') {
      state.pago[campo] = '0';
    } else if (key === 'back') {
      cur = cur.length > 1 ? cur.slice(0, -1) : '0';
      state.pago[campo] = sanitizarMonto(cur);
    } else if (/^[0-9]+$/.test(String(key))) {
      if (cur === '0') cur = String(key);
      else cur = cur + String(key);
      state.pago[campo] = sanitizarMonto(cur);
    }
    actualizarPagoUI();
  }

  function aplicarExacto() {
    var total = cartTotal();
    var campo = state.pago.campo === 'transferencia' ? 'transferencia' : 'efectivo';
    var otro = campo === 'efectivo'
      ? (parseInt(state.pago.transferencia, 10) || 0)
      : (parseInt(state.pago.efectivo, 10) || 0);
    var monto = total - otro;
    if (monto < 0) monto = 0;
    state.pago[campo] = String(monto);
    actualizarPagoUI();
  }

  function limpiarPago() {
    state.pago.efectivo = '0';
    state.pago.transferencia = '0';
    actualizarPagoUI();
  }

  function onMontoInput(campo) {
    var el = campo === 'efectivo' ? $('inputEfectivo') : $('inputTransferencia');
    state.pago[campo] = sanitizarMonto(el ? el.value : '0');
    if (el) el.value = state.pago[campo];
    actualizarPagoUI();
  }

  /* ---------- Cobro: fiado ---------- */
  function setModoFiado(modo) {
    state.fiado.modo = modo === 'nuevo' ? 'nuevo' : 'existente';
    var be = $('btnFiadoExistente');
    var bn = $('btnFiadoNuevo');
    if (be) be.className = 'btn btn-outline' + (state.fiado.modo === 'existente' ? ' active' : '');
    if (bn) bn.className = 'btn btn-outline' + (state.fiado.modo === 'nuevo' ? ' active' : '');
    var boxE = $('fiadoExistenteBox');
    var boxN = $('fiadoNuevoBox');
    if (boxE) boxE.className = state.fiado.modo === 'nuevo' ? 'hidden' : '';
    if (boxN) boxN.className = state.fiado.modo === 'nuevo' ? '' : 'hidden';
    actualizarBotonConfirmar();
  }

  function deudorCoincide(d, q) {
    if (!q) return true;
    if (norm(d.nombre_display).indexOf(q) >= 0) return true;
    if (norm(d.nombre).indexOf(q) >= 0) return true;
    if (norm(d.apellido).indexOf(q) >= 0) return true;
    if (norm(d.alias).indexOf(q) >= 0) return true;
    if (norm(d.nombre_completo).indexOf(q) >= 0) return true;
    if (d.ci && norm(d.ci).indexOf(q) >= 0) return true;
    return false;
  }

  function renderFiadoList() {
    var cont = $('listaDeudores');
    if (!cont) return;
    var q = norm(state.fiado.busqueda).replace(/^\s+|\s+$/g, '');
    var html = '';
    var n = 0;
    for (var i = 0; i < state.deudores.length; i++) {
      var d = state.deudores[i];
      if (!deudorCoincide(d, q)) continue;
      n++;
      if (n > 80) break;
      var sel = state.fiado.deudorId !== null && String(state.fiado.deudorId) === String(d.id);
      html += '<div class="deudor-item' + (sel ? ' selected' : '') + '" data-deudor-id="' + esc(d.id) + '" role="button" tabindex="0">';
      html += '<div class="deudor-info"><div class="deudor-name">' + esc(d.nombre_display) + '</div>';
      var extra = [];
      if (d.alias) extra.push('Alias: ' + d.alias);
      if (d.ci) extra.push('CI: ' + d.ci);
      if (d.telefono) extra.push('Tel: ' + d.telefono);
      if (extra.length) html += '<div class="deudor-alias">' + esc(extra.join(' · ')) + '</div>';
      html += '</div><div class="deudor-saldo"><span>Saldo</span><strong>' + fmtMoney(d.saldo) + '</strong></div></div>';
    }
    if (n === 0) {
      html = '<div class="deudor-vacio">' +
        (state.deudores.length
          ? 'Sin coincidencias. Prueba con otro nombre o registra un deudor nuevo.'
          : 'No hay deudores en la copia local. Usa «Nuevo deudor».') +
        '</div>';
    }
    cont.innerHTML = html;
  }

  function seleccionarDeudor(id) {
    var d = buscarDeudor(id);
    if (!d) return;
    state.fiado.deudorId = d.id;
    renderFiadoList();
    actualizarBotonConfirmar();
  }

  /* ---------- Confirmar venta (efectivo / transferencia / mixto / fiado) ---------- */
  function confirmarCobro() {
    if (!state.turno) {
      toast('No hay turno local activo. Abre un turno para vender.', 'error');
      cerrarModal('modalCobro');
      return;
    }
    if (!state.carrito.length) {
      toast('El carrito está vacío.', 'warn');
      cerrarModal('modalCobro');
      return;
    }
    cancelarVueltaAlServidor();
    var total = cartTotal();
    var ts = ahoraISO();
    var offlineId = nuevoOfflineId();
    var snapshot = snapshotItemsCarrito();
    var resumen = resumenCarritoTexto();
    var venta = null;
    var ticket = null;
    var i;

    if (state.cobroTab === 'fiado') {
      var deudorId = null;
      var deudorNuevo = null;
      var deudorNombre = '';
      var deudorSaldo = null;
      var esNuevo = false;
      if (state.fiado.modo === 'existente') {
        var d = buscarDeudor(state.fiado.deudorId);
        if (!d) {
          toast('Selecciona un deudor para la venta fiada.', 'warn');
          return;
        }
        deudorId = d.id;
        deudorNombre = d.nombre_display;
        deudorSaldo = d.saldo;
      } else {
        var nn = $('nuevoDeudorNombre');
        var na = $('nuevoDeudorAlias');
        var nombre = valorRecortado('nuevoDeudorNombre');
        var alias = valorRecortado('nuevoDeudorAlias');
        var apellido = valorRecortado('nuevoDeudorApellido');
        var ci = valorRecortado('nuevoDeudorCi');
        if (!nombre) {
          toast('Escribe el nombre del nuevo deudor.', 'warn');
          if (nn) nn.focus();
          return;
        }
        if (!alias) {
          toast('Escribe el alias del nuevo deudor (el servidor lo necesita para crearlo).', 'warn');
          if (na) na.focus();
          return;
        }
        deudorNuevo = { nombre: nombre, alias: alias, apellido: apellido, ci: ci };
        deudorNombre = (nombre + ' ' + apellido).replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
        if (alias) deudorNombre += ' (' + alias + ')';
        esNuevo = true;
      }
      if (!(total > 0)) {
        toast('El total debe ser mayor a 0.', 'warn');
        return;
      }
      var itemsFiado = [];
      for (i = 0; i < state.carrito.length; i++) {
        var itf = state.carrito[i];
        itemsFiado.push({
          producto_id: itf.producto_id,
          cantidad: round3(itf.cantidad),
          presentacion_id: (itf.presentacion_id === undefined) ? null : itf.presentacion_id
        });
      }
      venta = {
        offline_id: offlineId,
        tipo: 'fiado',
        deudor_id: deudorId,
        items: itemsFiado,
        motivo: 'Venta offline',
        creado_en: ts
      };
      if (esNuevo) venta.deudor_nuevo = deudorNuevo;
      venta._total = total;
      venta._resumen = resumen;
      venta._items = snapshot;
      venta._tipo_label = 'Fiado';
      venta._deudor_nombre = deudorNombre;
      ticket = {
        offline_id: offlineId,
        tipo: 'fiado',
        tipo_label: 'Fiado',
        fecha: ts,
        items: snapshot,
        total: total,
        turno: state.turno.numero,
        cajera: state.turno.cajera,
        deudor: { nombre: deudorNombre, saldo: deudorSaldo, nuevo: esNuevo }
      };
    } else {
      var ef = parseInt(state.pago.efectivo, 10) || 0;
      var tf = parseInt(state.pago.transferencia, 10) || 0;
      var pagado = ef + tf;
      if (!(total > 0)) {
        toast('El total debe ser mayor a 0.', 'warn');
        return;
      }
      if (pagado < total) {
        toast('El monto pagado es insuficiente. Faltan ' + fmtMoney(total - pagado) + '.', 'warn');
        return;
      }
      var metodo = 'efectivo';
      if (ef > 0 && tf > 0) metodo = 'mixto';
      else if (tf > 0) metodo = 'transferencia';
      var itemsEf = [];
      for (i = 0; i < state.carrito.length; i++) {
        var ite = state.carrito[i];
        itemsEf.push({
          id: ite.producto_id,
          cantidad: round3(ite.cantidad),
          presentacion_id: (ite.presentacion_id === undefined) ? null : ite.presentacion_id
        });
      }
      venta = {
        offline_id: offlineId,
        tipo: 'efectivo',
        items: itemsEf,
        metodo_pago: metodo,
        monto_recibido: ef,
        monto_transferencia: tf,
        creado_en: ts
      };
      venta._total = total;
      venta._resumen = resumen;
      venta._items = snapshot;
      var metodoLabel = metodo === 'mixto' ? 'Efectivo + Transferencia' : (metodo === 'transferencia' ? 'Transferencia' : 'Efectivo');
      venta._tipo_label = metodoLabel;
      ticket = {
        offline_id: offlineId,
        tipo: 'efectivo',
        tipo_label: metodoLabel,
        fecha: ts,
        items: snapshot,
        total: total,
        turno: state.turno.numero,
        cajera: state.turno.cajera,
        metodo: metodo,
        efectivo: ef,
        transferencia: tf,
        cambio: pagado - total
      };
    }

    state.cola.push(venta);
    guardarCola();
    state.carrito = [];
    guardarCarrito();
    cerrarModal('modalCobro');
    state.pago.efectivo = '0';
    state.pago.transferencia = '0';
    renderCatalog();
    renderCart();
    actualizarBanner();
    renderColaSiAbierto();
    state.ticket = ticket;
    renderTicket();
    abrirModal('modalTicket');
    toast('Venta guardada offline · ' + offlineId + '. Pendiente de sincronizar.', 'success', 3200);
    setTimeout(cicloAutoSync, 400);
  }

  /* ---------- Ticket offline (vista e impresión) ---------- */
  function renderTicket() {
    var cont = $('ticketContenido');
    if (!cont) return;
    var t = state.ticket;
    if (!t) {
      cont.innerHTML = '';
      return;
    }
    var html = '<div class="tk-head">';
    html += '<div class="tk-badge">⏳ PENDIENTE DE SINCRONIZAR</div>';
    html += '<div class="tk-id">' + esc(t.offline_id) + '</div>';
    html += '<div class="tk-title">Comprobante de venta offline</div>';
    html += '<div class="tk-sub">Turno ' + esc(t.turno) + ' · Cajera: ' + esc(t.cajera) + '<br>' + esc(fmtFechaHora(t.fecha, true)) + '</div>';
    html += '</div>';
    html += '<div class="tk-total">' + fmtMoney(t.total) + '</div>';
    html += '<div class="tk-sub">Total de la venta · ' + esc(t.tipo_label) + '</div>';
    html += '<div class="tk-items">';
    for (var i = 0; i < t.items.length; i++) {
      var it = t.items[i];
      html += '<div class="tk-item">';
      html += '<div class="tk-item-left"><strong>' + esc(fmtCantidad(it.cantidad)) + ' × ' + esc(it.nombre) + '</strong>';
      html += '<small>' + esc(it.presentacion || 'Unidad') + ' · ' + fmtMoney(it.precio) + ' c/u</small></div>';
      html += '<div class="tk-item-right">' + fmtMoney(it.subtotal) + '</div>';
      html += '</div>';
    }
    html += '</div>';

    if (t.tipo === 'fiado') {
      html += '<div class="tk-deudor"><strong>📒 Fiado a: ' + esc(t.deudor.nombre) + '</strong>';
      if (t.deudor.nuevo) {
        html += 'Deudor nuevo · se creará en el servidor al sincronizar.<br>';
      } else if (t.deudor.saldo !== null && t.deudor.saldo !== undefined) {
        html += 'Saldo anterior: ' + fmtMoney(t.deudor.saldo) + '<br>';
      }
      html += 'La deuda queda pendiente de pago. Total fiado: ' + fmtMoney(t.total) + '.</div>';
    } else {
      html += '<div class="tk-line"><span>Método de pago</span><span>' + esc(t.tipo_label) + '</span></div>';
      if (t.efectivo > 0) {
        html += '<div class="tk-line"><span>Efectivo recibido</span><span>' + fmtMoney(t.efectivo) + '</span></div>';
      }
      if (t.transferencia > 0) {
        html += '<div class="tk-line"><span>Transferencia</span><span>' + fmtMoney(t.transferencia) + '</span></div>';
      }
      html += '<div class="tk-line total"><span>Total</span><span>' + fmtMoney(t.total) + '</span></div>';
      html += '<div class="tk-line cambio"><span>Cambio</span><strong>' + fmtMoney(t.cambio) + '</strong></div>';
    }
    html += '<div class="tk-note">Este comprobante es una constancia local. La venta se registrará en el servidor cuando se sincronice.</div>';
    cont.innerHTML = html;
  }

  function textoPlanoTicket(t) {
    if (!t) return '';
    var lineas = [];
    var sep = '--------------------------------';
    lineas.push('DONDE CLAUDIA - POS EMERGENCIA');
    lineas.push('COMPROBANTE DE VENTA OFFLINE');
    lineas.push('*** PENDIENTE DE SINCRONIZAR ***');
    lineas.push('ID: ' + t.offline_id);
    lineas.push('Fecha: ' + fmtFechaHora(t.fecha, true));
    lineas.push('Turno: ' + t.turno + '  Cajera: ' + t.cajera);
    lineas.push(sep);
    for (var i = 0; i < t.items.length; i++) {
      var it = t.items[i];
      lineas.push(fmtCantidad(it.cantidad) + ' x ' + it.nombre);
      lineas.push('   ' + (it.presentacion || 'Unidad') + ' @ ' + fmtMoney(it.precio) + ' = ' + fmtMoney(it.subtotal));
    }
    lineas.push(sep);
    lineas.push('TOTAL: ' + fmtMoney(t.total));
    if (t.tipo === 'fiado') {
      lineas.push('FIADO A: ' + t.deudor.nombre);
      if (t.deudor.nuevo) lineas.push('(Deudor nuevo - se crea al sincronizar)');
      else if (t.deudor.saldo !== null && t.deudor.saldo !== undefined) lineas.push('Saldo anterior: ' + fmtMoney(t.deudor.saldo));
      lineas.push('Deuda pendiente de pago.');
    } else {
      lineas.push('Metodo: ' + t.tipo_label);
      if (t.efectivo > 0) lineas.push('Efectivo: ' + fmtMoney(t.efectivo));
      if (t.transferencia > 0) lineas.push('Transferencia: ' + fmtMoney(t.transferencia));
      lineas.push('Cambio: ' + fmtMoney(t.cambio));
    }
    lineas.push(sep);
    lineas.push('Venta guardada en este dispositivo.');
    lineas.push('Se registrara en el servidor al sincronizar.');
    return lineas.join('\n');
  }

  function imprimirTicket() {
    var t = state.ticket;
    if (!t) return;
    var area = $('printArea');
    if (area) area.textContent = textoPlanoTicket(t);
    try {
      window.print();
    } catch (e) {
      toast('La impresión no está disponible en este dispositivo.', 'warn');
    }
  }

  /* ---------- Cola de ventas pendientes ---------- */
  function tipoLabelVenta(v) {
    if (v.tipo === 'fiado') return 'Fiado';
    if (v.metodo_pago === 'mixto') return 'Mixto';
    if (v.metodo_pago === 'transferencia') return 'Transferencia';
    return 'Efectivo';
  }

  function totalVentaGuardada(v) {
    if (typeof v._total === 'number' && v._total === v._total) return v._total;
    var s = 0;
    if (esArray(v._items)) {
      for (var i = 0; i < v._items.length; i++) s += num(v._items[i].subtotal, 0);
    }
    return s;
  }

  function nombreDeudorVenta(v) {
    if (v._deudor_nombre) return v._deudor_nombre;
    if (v.deudor_nuevo) {
      var n = String(v.deudor_nuevo.nombre || '') + ' ' + String(v.deudor_nuevo.apellido || '');
      n = n.replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
      if (v.deudor_nuevo.alias) n += ' (' + v.deudor_nuevo.alias + ')';
      return n;
    }
    if (v.deudor_id !== null && v.deudor_id !== undefined) {
      var d = buscarDeudor(v.deudor_id);
      if (d) return d.nombre_display;
    }
    return '';
  }

  function renderCola() {
    var aviso = $('colaAviso');
    var lista = $('colaLista');
    if (!aviso || !lista) return;
    var n = state.cola.length;
    var avisoTxt = '';
    var avisoCls = 'cola-aviso';
    if (!bridgeDisponible()) {
      avisoCls = 'cola-aviso cola-error';
      avisoTxt = 'Sincronización no disponible: esta página se está ejecutando fuera de la app Android. Las ventas quedan guardadas localmente en este dispositivo.';
    } else if (state.syncState.syncing) {
      avisoTxt = 'Sincronizando ventas con el servidor…';
    } else if (state.syncState.error) {
      avisoCls = 'cola-aviso cola-error';
      avisoTxt = 'Último intento de sincronización: ' + state.syncState.error;
    } else if (n === 0) {
      avisoTxt = 'No hay ventas pendientes. Todo está sincronizado.';
    } else {
      avisoTxt = (n === 1 ? 'Hay 1 venta pendiente.' : 'Hay ' + n + ' ventas pendientes.') +
        ' Se envían al servidor automáticamente cada 20 s o al pulsar «Sincronizar ahora». Las ventas con error se conservan para revisarlas.';
    }
    aviso.className = avisoCls;
    aviso.textContent = avisoTxt;

    if (n === 0) {
      lista.innerHTML = '<div class="cola-vacio">📭 No hay ventas pendientes de sincronizar.</div>';
      actualizarBotonesSync();
      return;
    }

    var html = '';
    for (var i = 0; i < state.cola.length; i++) {
      var v = state.cola[i];
      var tipo = tipoLabelVenta(v);
      var esFiado = v.tipo === 'fiado';
      var total = totalVentaGuardada(v);
      html += '<div class="cola-item">';
      html += '<div class="cola-top"><div><span class="cola-id">' + esc(v.offline_id) + '</span>' +
        '<span class="cola-tipo' + (esFiado ? ' fiado' : '') + '">' + esc(tipo) + '</span></div>' +
        '<div class="cola-total">' + fmtMoney(total) + '</div></div>';
      var meta = '🕒 ' + fmtFechaHora(v.creado_en, true);
      if (esFiado) {
        var nd = nombreDeudorVenta(v);
        if (nd) meta += ' · Deudor: ' + nd + (v.deudor_nuevo ? ' · deudor nuevo' : '');
      } else if (v.metodo_pago === 'mixto') {
        meta += ' · Efectivo ' + fmtMoney(v.monto_recibido) + ' + Transf. ' + fmtMoney(v.monto_transferencia);
      } else if (v.metodo_pago === 'transferencia') {
        meta += ' · Transferencia ' + fmtMoney(v.monto_transferencia);
      }
      html += '<div class="cola-meta">' + esc(meta) + '</div>';
      if (v._resumen) html += '<div class="cola-resumen">' + esc(v._resumen) + '</div>';
      if (v._error) html += '<div class="cola-error-txt">⚠️ ' + esc(v._error) + '</div>';
      html += '</div>';
    }
    lista.innerHTML = html;
    actualizarBotonesSync();
  }

  function renderColaSiAbierto() {
    if (modalAbierto('modalCola')) renderCola();
  }

  function abrirModalCola() {
    renderCola();
    abrirModal('modalCola');
  }

  /* ---------- Sincronización con el servidor ---------- */
  function cancelarVueltaAlServidor() {
    if (state.redirectTimer) {
      clearTimeout(state.redirectTimer);
      state.redirectTimer = null;
    }
    if (state.syncState.mensaje && state.syncState.mensaje.indexOf('volviendo') >= 0) {
      state.syncState.mensaje = null;
      actualizarBanner();
    }
  }

  function limpiarVentaParaSync(v) {
    var out = {};
    for (var k in v) {
      if (!Object.prototype.hasOwnProperty.call(v, k)) continue;
      if (k.charAt(0) === '_') continue;
      out[k] = v[k];
    }
    if (esArray(out.items)) {
      var items = [];
      for (var i = 0; i < out.items.length; i++) {
        var it = out.items[i];
        var presId = (it.presentacion_id === undefined) ? null : it.presentacion_id;
        if (out.tipo === 'fiado') {
          items.push({ producto_id: it.producto_id, cantidad: it.cantidad, presentacion_id: presId });
        } else {
          items.push({ id: it.id, cantidad: it.cantidad, presentacion_id: presId });
        }
      }
      out.items = items;
    }
    if (out.tipo === 'fiado' && out.deudor_id === undefined) out.deudor_id = null;
    return out;
  }

  function programarVueltaAlServidor() {
    cancelarVueltaAlServidor();
    if (state.cola.length > 0) return;
    state.syncState.mensaje = 'Todo sincronizado · volviendo al servidor…';
    actualizarBanner();
    renderColaSiAbierto();
    toast('Todo sincronizado. Volviendo al servidor…', 'success', 2400);
    state.redirectTimer = setTimeout(function () {
      state.redirectTimer = null;
      if (state.cola.length > 0) return;
      if (!bridgeDisponible()) return;
      bridgeIrAlServidor();
    }, REDIRECT_DELAY_MS);
  }

  function refrescarDesdeServidor(bridge) {
    if (!bridge || typeof bridge.getJson !== 'function') return;
    // Catálogo
    try {
      var jcat = JSON.parse(String(bridge.getJson(RUTA_CATALOGO)));
      if (jcat && !jcat.__error && esArray(jcat.productos) && jcat.productos.length > 0) {
        var payloadCat = {
          productos: jcat.productos,
          categorias: esArray(jcat.categorias) ? jcat.categorias : [],
          actualizado_en: ahoraISO()
        };
        lsSet(K_CATALOGO, payloadCat);
        state.catalogo = normalizarCatalogo(payloadCat);
        if (state.filtro.categoria && !buscarCategoria(state.filtro.categoria)) {
          state.filtro.categoria = '';
        }
        renderChips();
        renderCatalog();
        renderCart();
        // El catálogo del respaldo trae también los deudores (el
        // secundario no sirve /pos/deudores/).
        if (esArray(jcat.deudores)) {
          lsSet(K_DEUDORES, { deudores: jcat.deudores, actualizado_en: ahoraISO() });
          state.deudores = normalizarDeudores(jcat.deudores);
          renderFiadoList();
        }
      }
    } catch (e) { /* la caché local sigue disponible */ }

    // Deudores
    try {
      var jdeu = JSON.parse(String(bridge.getJson(RUTA_DEUDORES)));
      if (jdeu && !jdeu.__error && esArray(jdeu.deudores)) {
        lsSet(K_DEUDORES, { deudores: jdeu.deudores, actualizado_en: ahoraISO() });
        state.deudores = normalizarDeudores(jdeu.deudores);
        if (state.fiado.deudorId !== null && !buscarDeudor(state.fiado.deudorId)) {
          state.fiado.deudorId = null;
        }
        renderFiadoList();
        actualizarBotonConfirmar();
        renderColaSiAbierto();
      }
    } catch (e2) { /* la copia local sigue disponible */ }
  }

  function sincronizar(manual) {
    if (state.syncState.syncing) {
      if (manual) toast('Sincronización en curso. Espera un momento…', 'info', 1800);
      return;
    }
    if (!getBridge()) {
      state.syncState.error = 'Sincronización no disponible fuera de la app Android.';
      actualizarBanner();
      renderColaSiAbierto();
      if (manual) {
        toast('Sincronización no disponible en este navegador. El resto de funciones sigue operando localmente.', 'warn', 4500);
      }
      return;
    }
    if (state.cola.length === 0) {
      if (manual) toast('No hay ventas pendientes de sincronizar.', 'info');
      return;
    }
    if (!state.turno) {
      state.syncState.error = 'No hay turno local activo para asociar las ventas.';
      actualizarBanner();
      renderColaSiAbierto();
      if (manual) toast(state.syncState.error, 'error', 4000);
      return;
    }
    state.syncState.syncing = true;
    state.syncState.error = null;
    state.syncState.mensaje = null;
    actualizarBanner();
    renderColaSiAbierto();
    // Pequeño retardo para que la interfaz muestre "Sincronizando…" antes de la llamada al puente.
    setTimeout(function () { ejecutarSincronizacion(manual); }, 30);
  }

  function ejecutarSincronizacion(manual) {
    var bridge = getBridge();
    if (!bridge) {
      state.syncState.syncing = false;
      actualizarBanner();
      renderColaSiAbierto();
      return;
    }

    var pong = '';
    try { pong = String(bridge.ping() || ''); } catch (e) { pong = ''; }
    if (pong === 'BACKUP') {
      // Principal caído, respaldo disponible: actualizar catálogo en
      // solo lectura. Las ventas NO se envían al respaldo; siguen en
      // la cola hasta que vuelva el principal.
      state.syncState.syncing = false;
      state.syncState.error = null;
      state.syncState.mensaje = null;
      state.bridgeOk = 'backup';
      actualizarBanner();
      renderColaSiAbierto();
      refrescarDesdeServidor(bridge);
      if (manual) toast('Principal caído: catálogo del respaldo. Las ventas se guardan en cola hasta que vuelva.', 'warn', 4500);
      return;
    }
    if (pong !== 'OK') {
      state.syncState.syncing = false;
      state.bridgeOk = false;
      actualizarBanner();
      renderColaSiAbierto();
      if (manual) toast('Sin conexión con el servidor. Se reintentará automáticamente cada 20 s.', 'warn', 3800);
      return;
    }
    state.bridgeOk = true;

    if (!state.cola.length || !state.turno) {
      state.syncState.syncing = false;
      actualizarBanner();
      renderColaSiAbierto();
      return;
    }

    var ventas = [];
    for (var i = 0; i < state.cola.length; i++) {
      ventas.push(limpiarVentaParaSync(state.cola[i]));
    }
    var payload = {
      turno_local: {
        numero: state.turno.numero,
        cajera: state.turno.cajera,
        abierto_en: state.turno.abierto_en
      },
      ventas: ventas
    };

    var resp = null;
    var errorGlobal = null;
    try {
      var raw = bridge.postJson(RUTA_SYNC, JSON.stringify(payload));
      resp = JSON.parse(String(raw));
    } catch (e2) {
      errorGlobal = 'Respuesta inválida del servidor: ' + (e2 && e2.message ? e2.message : String(e2));
    }
    if (!errorGlobal) {
      if (!resp || typeof resp !== 'object') {
        errorGlobal = 'Respuesta vacía del servidor.';
      } else if (resp.__error) {
        errorGlobal = String(resp.__error) + (resp.status ? ' (HTTP ' + resp.status + ')' : '');
      } else if (resp.ok !== true) {
        var tolerar = esArray(resp.sincronizadas) || esArray(resp.ya_existentes) ||
          (resp.errores && typeof resp.errores === 'object');
        if (!tolerar) {
          errorGlobal = 'El servidor no confirmó la sincronización.' + (resp.error ? ' ' + resp.error : '');
        }
      }
    }
    if (errorGlobal) {
      state.syncState.syncing = false;
      state.syncState.error = errorGlobal;
      actualizarBanner();
      renderColaSiAbierto();
      if (manual) toast('No se pudo sincronizar: ' + errorGlobal, 'error', 5000);
      return;
    }

    var sincronizadas = esArray(resp.sincronizadas) ? resp.sincronizadas : [];
    var yaExistentes = esArray(resp.ya_existentes) ? resp.ya_existentes : [];
    var errores = (resp.errores && typeof resp.errores === 'object') ? resp.errores : {};
    var hechas = {};
    var j;
    for (j = 0; j < sincronizadas.length; j++) hechas[String(sincronizadas[j])] = true;
    for (j = 0; j < yaExistentes.length; j++) hechas[String(yaExistentes[j])] = true;

    var restantes = [];
    var nSync = 0;
    for (j = 0; j < state.cola.length; j++) {
      var v = state.cola[j];
      var oid = String(v.offline_id);
      if (hechas[oid]) {
        nSync++;
        continue;
      }
      if (Object.prototype.hasOwnProperty.call(errores, oid) && errores[oid]) {
        v._error = String(errores[oid]);
      }
      restantes.push(v);
    }
    // Errores reportados para ventas que no quedaron resueltas
    var totalErrores = 0;
    for (var k in errores) {
      if (Object.prototype.hasOwnProperty.call(errores, k) && errores[k] && !hechas[k]) totalErrores++;
    }

    state.cola = restantes;
    guardarCola();
    state.syncState.syncing = false;
    state.syncState.error = null;
    state.ultimaSync = ahoraISO();
    lsSet(K_ULTIMA_SYNC, state.ultimaSync);
    state.syncState.mensaje = nSync > 0
      ? (nSync + ' venta' + (nSync === 1 ? '' : 's') + ' sincronizada' + (nSync === 1 ? '' : 's'))
      : 'Servidor disponible';
    actualizarBanner();
    renderColaSiAbierto();

    if (nSync > 0) {
      toast(nSync + ' venta' + (nSync === 1 ? '' : 's') + ' sincronizada' + (nSync === 1 ? '' : 's') + '.', 'success', 3200);
    }
    var nPendErr = 0;
    for (j = 0; j < state.cola.length; j++) {
      if (state.cola[j]._error) nPendErr++;
    }
    if (nPendErr > 0 && (manual || nSync > 0)) {
      toast(nPendErr + ' venta' + (nPendErr === 1 ? '' : 's') + ' con error. Revisa la cola.', 'error', 4800);
    }

    // Refrescar catálogo y deudores desde el servidor (y persistirlos en localStorage)
    refrescarDesdeServidor(bridge);

    // Si la cola quedó vacía y sin errores, volver al servidor tras 2 s
    if (state.cola.length === 0 && totalErrores === 0) {
      programarVueltaAlServidor();
    }
  }

  function cicloAutoSync() {
    if (state.syncState.syncing) return;
    var bridge = getBridge();
    if (!bridge) {
      actualizarBanner();
      return;
    }
    if (state.cola.length > 0 && state.turno) {
      sincronizar(false);
      return;
    }
    // Sin ventas pendientes (o sin turno): solo comprobar conexión para el banner
    var ok = bridgePing() === 'OK';
    if (state.bridgeOk !== ok || (ok && state.syncState.error)) {
      state.bridgeOk = ok;
      if (ok && state.syncState.error) state.syncState.error = null;
      actualizarBanner();
      renderColaSiAbierto();
    }
  }

  function intentarIrAlServidor() {
    if (!bridgeDisponible()) {
      toast('No disponible: esta página se está ejecutando fuera de la app Android.', 'warn', 3800);
      return;
    }
    var pong = bridgePing();
    if (pong !== 'OK') {
      state.bridgeOk = false;
      actualizarBanner();
      toast('El servidor sigue sin responder. Continuamos en modo emergencia.', 'warn', 3500);
      return;
    }
    state.bridgeOk = true;
    var msg = '¿Volver al POS en línea?';
    if (state.cola.length > 0) {
      msg = 'Hay ' + state.cola.length + ' venta' + (state.cola.length === 1 ? '' : 's') +
        ' sin sincronizar. Si vuelves al servidor ahora, quedarán guardadas en este dispositivo para la próxima emergencia. ¿Continuar?';
    }
    if (!window.confirm(msg)) return;
    bridgeIrAlServidor();
  }

  /* ---------- Toasts ---------- */
  function toast(msg, tipo, ms) {
    var wrap = $('toastWrap');
    if (!wrap) return;
    var el = document.createElement('div');
    var t = tipo || 'info';
    el.className = 'toast toast-' + t;
    el.textContent = String(msg);
    wrap.appendChild(el);
    while (wrap.children && wrap.children.length > 3) {
      wrap.removeChild(wrap.children[0]);
    }
    try {
      window.setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
      }, ms || 2800);
    } catch (e) { /* nada */ }
  }

  /* ---------- Eventos ---------- */
  function on(id, evento, fn) {
    var el = $(id);
    if (el) el.addEventListener(evento, fn, false);
  }

  function buscarConAttr(el, attr, raiz) {
    while (el && el !== raiz && el.nodeType === 1) {
      if (el.getAttribute && el.getAttribute(attr) !== null) return el;
      el = el.parentNode;
    }
    return null;
  }

  function indiceDe(el) {
    var n = parseInt(el.getAttribute('data-idx'), 10);
    return (n === n) ? n : -1;
  }

  function bindEvents() {
    // Turno
    on('formTurno', 'submit', abrirTurno);
    on('btnCerrarTurno', 'click', cerrarTurno);

    // Búsqueda y categorías
    var inpBuscar = $('inputBuscar');
    if (inpBuscar) {
      inpBuscar.addEventListener('input', function () {
        state.filtro.texto = inpBuscar.value || '';
        renderCatalog();
      }, false);
    }
    on('btnLimpiarBusqueda', 'click', function () {
      var el = $('inputBuscar');
      if (el) {
        el.value = '';
        state.filtro.texto = '';
        renderCatalog();
        el.focus();
      }
    });
    var chips = $('chipsCategorias');
    if (chips) {
      chips.addEventListener('click', function (e) {
        var btn = buscarConAttr(e.target, 'data-cat', chips);
        if (!btn) return;
        state.filtro.categoria = btn.getAttribute('data-cat') || '';
        renderChips();
        renderCatalog();
      }, false);
    }

    // Catálogo (delegación)
    var grid = $('catalogoGrid');
    if (grid) {
      grid.addEventListener('click', function (e) {
        var btn = buscarConAttr(e.target, 'data-action', grid);
        if (!btn) return;
        var accion = btn.getAttribute('data-action');
        var id = btn.getAttribute('data-id');
        if (accion === 'card-menos') cardCambiarQty(id, -1);
        else if (accion === 'card-mas') cardCambiarQty(id, 1);
        else if (accion === 'card-agregar') cardAgregar(id);
      }, false);
      grid.addEventListener('change', function (e) {
        var t = e.target;
        if (t && t.getAttribute && t.getAttribute('data-role') === 'card-pres') {
          cardCambiarPres(t.getAttribute('data-id'), t.value);
        }
      }, false);
    }

    // Carrito (delegación)
    var cartBox = $('cartItems');
    if (cartBox) {
      cartBox.addEventListener('click', function (e) {
        var btn = buscarConAttr(e.target, 'data-action', cartBox);
        if (!btn) return;
        var accion = btn.getAttribute('data-action');
        var idx = indiceDe(btn);
        if (idx < 0) return;
        if (accion === 'cart-menos') cartCambiarQty(idx, -1);
        else if (accion === 'cart-mas') cartCambiarQty(idx, 1);
        else if (accion === 'cart-quitar') cartQuitar(idx);
      }, false);
      cartBox.addEventListener('change', function (e) {
        var t = e.target;
        if (!t || !t.getAttribute) return;
        var role = t.getAttribute('data-role');
        var idx = indiceDe(t);
        if (idx < 0) return;
        if (role === 'cart-qty') cartFijarCantidad(idx, t.value);
        else if (role === 'cart-pres') cartCambiarPres(idx, t.value);
      }, false);
      cartBox.addEventListener('keydown', function (e) {
        var t = e.target;
        if (!t || !t.getAttribute) return;
        if (t.getAttribute('data-role') !== 'cart-qty') return;
        if (e.keyCode === 13 || e.key === 'Enter') {
          e.preventDefault();
          t.blur();
        }
      }, false);
    }
    on('btnVaciarCarrito', 'click', cartVaciar);
    on('btnCobrar', 'click', abrirCobro);

    // Cierre de modales (botones data-close y fondo)
    document.addEventListener('click', function (e) {
      var cerrar = buscarConAttr(e.target, 'data-close', document.body);
      if (cerrar) {
        cerrarModal(cerrar.getAttribute('data-close'));
        return;
      }
      var t = e.target;
      if (t && t.nodeType === 1 && t.className && (' ' + t.className + ' ').indexOf(' modal ') >= 0) {
        if (t.id === 'modalCobro' || t.id === 'modalCola' || t.id === 'modalTicket') {
          cerrarModal(t.id);
        }
      }
    }, false);
    document.addEventListener('keydown', function (e) {
      if (e.keyCode === 27 || e.key === 'Escape') {
        if (modalAbierto('modalTicket')) cerrarModal('modalTicket');
        else if (modalAbierto('modalCola')) cerrarModal('modalCola');
        else if (modalAbierto('modalCobro')) cerrarModal('modalCobro');
      }
    }, false);

    // Cobro: pestañas
    on('tabEfectivo', 'click', function () { fijarTabCobro('efectivo'); });
    on('tabFiado', 'click', function () { fijarTabCobro('fiado'); });

    // Cobro: campos de monto
    var fe = $('fieldEfectivo');
    if (fe) {
      fe.addEventListener('click', function (e) {
        setCampoPago('efectivo');
        var inp = $('inputEfectivo');
        if (inp && e.target !== inp) inp.focus();
      }, false);
    }
    var ft = $('fieldTransferencia');
    if (ft) {
      ft.addEventListener('click', function (e) {
        setCampoPago('transferencia');
        var inp = $('inputTransferencia');
        if (inp && e.target !== inp) inp.focus();
      }, false);
    }
    var ie = $('inputEfectivo');
    if (ie) {
      ie.addEventListener('focus', function () { setCampoPago('efectivo'); }, false);
      ie.addEventListener('click', function () { setCampoPago('efectivo'); }, false);
      ie.addEventListener('input', function () { onMontoInput('efectivo'); }, false);
    }
    var itf = $('inputTransferencia');
    if (itf) {
      itf.addEventListener('focus', function () { setCampoPago('transferencia'); }, false);
      itf.addEventListener('click', function () { setCampoPago('transferencia'); }, false);
      itf.addEventListener('input', function () { onMontoInput('transferencia'); }, false);
    }
    var numpad = $('numpad');
    if (numpad) {
      numpad.addEventListener('click', function (e) {
        var btn = buscarConAttr(e.target, 'data-key', numpad);
        if (!btn) return;
        teclaNumpad(btn.getAttribute('data-key'));
      }, false);
    }
    on('btnExacto', 'click', aplicarExacto);
    on('btnLimpiarPago', 'click', limpiarPago);
    on('btnConfirmarCobro', 'click', confirmarCobro);

    // Cobro: fiado
    on('btnFiadoExistente', 'click', function () { setModoFiado('existente'); });
    on('btnFiadoNuevo', 'click', function () { setModoFiado('nuevo'); });
    var ibd = $('inputBuscarDeudor');
    if (ibd) {
      ibd.addEventListener('input', function () {
        state.fiado.busqueda = ibd.value || '';
        renderFiadoList();
      }, false);
    }
    var listaDeu = $('listaDeudores');
    if (listaDeu) {
      listaDeu.addEventListener('click', function (e) {
        var item = buscarConAttr(e.target, 'data-deudor-id', listaDeu);
        if (!item) return;
        seleccionarDeudor(item.getAttribute('data-deudor-id'));
      }, false);
    }
    var idsNuevos = ['nuevoDeudorNombre', 'nuevoDeudorAlias', 'nuevoDeudorApellido', 'nuevoDeudorCi'];
    for (var i = 0; i < idsNuevos.length; i++) {
      var elN = $(idsNuevos[i]);
      if (elN) elN.addEventListener('input', actualizarBotonConfirmar, false);
    }

    // Ticket
    on('btnImprimirTicket', 'click', imprimirTicket);

    // Cola y sincronización
    on('btnCola', 'click', abrirModalCola);
    on('btnSyncBanner', 'click', function () { sincronizar(true); });
    on('btnSyncCola', 'click', function () { sincronizar(true); });
    on('btnIrServidor', 'click', intentarIrAlServidor);
  }

  /* ---------- Inicio ---------- */
  function init() {
    cargarEstadoInicial();
    leerInfoBridge();
    bindEvents();
    if (state.turno) {
      mostrarApp();
    } else {
      mostrarGate();
    }
    actualizarBanner();
    window.setTimeout(cicloAutoSync, 1200);
    window.setInterval(cicloAutoSync, SYNC_INTERVAL_MS);
    // Incluso sin ventas en cola, refrescar catálogo cada 60 s desde
    // el principal o (si cayó) desde el respaldo de solo lectura.
    window.setInterval(function () {
      var pong = bridgePing();
      if (pong === 'OK' || pong === 'BACKUP') {
        state.bridgeOk = (pong === 'BACKUP') ? 'backup' : true;
        refrescarDesdeServidor(getBridge());
        actualizarBanner();
      }
    }, 60000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, false);
  } else {
    init();
  }

})();
