/* Service Worker de la tienda Donde Clau (PWA instalable en iPhone).
 *
 * - Navegación: red primero; sin conexión cae a la copia cacheada o a
 *   la página offline (/static/offline.html).
 * - Estáticos e imágenes: cache-first (con revalidación suave para
 *   estáticos) para que la app abierta desde el icono cargue instantáneo.
 * - /store/api/ SIEMPRE red: existencias en tiempo real, sin cache.
 * - Al cambiar VERSION se limpian los cachés viejos solos.
 */
const VERSION = 'dc-store-v1';
const CACHE_ASSETS = VERSION + '-assets';
const CACHE_PAGES = VERSION + '-pages';
const OFFLINE = '/static/offline.html';
const MAX_IMAGENES = 220;

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(CACHE_PAGES)
      .then(function (c) { return c.add(OFFLINE); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys
        .filter(function (k) { return k.indexOf(VERSION) !== 0; })
        .map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

function recortar(cache, max) {
  return cache.keys().then(function (reqs) {
    if (reqs.length <= max) return;
    // Las más viejas primero: se borran de a una hasta quedar en max.
    return Promise.all(
      reqs.slice(0, reqs.length - max).map(function (r) {
        return cache.delete(r);
      }));
  });
}

function revalidar(req) {
  fetch(req).then(function (r) {
    if (r && r.ok) {
      caches.open(CACHE_ASSETS).then(function (c) { c.put(req, r); });
    }
  }).catch(function () {});
}

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== location.origin) return;      // QR y fuentes: fuera
  if (url.pathname.indexOf('/store/api/') === 0) return;  // siempre fresco

  // Páginas: red primero, copia de respaldo, offline de última.
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req).then(function (r) {
        var copia = r.clone();
        caches.open(CACHE_PAGES).then(function (c) { c.put(req, copia); });
        return r;
      }).catch(function () {
        return caches.match(req).then(function (hit) {
          return hit || caches.match(OFFLINE);
        });
      })
    );
    return;
  }

  // Estáticos e imágenes de /media/: cache-first.
  var esImagen = url.pathname.indexOf('/media/') === 0;
  if (!(esImagen || url.pathname.indexOf('/static/') === 0)) return;

  event.respondWith(
    caches.match(req).then(function (hit) {
      if (hit) {
        if (!esImagen) revalidar(req);   // estáticos: refrescar por detrás
        return hit;
      }
      return fetch(req).then(function (r) {
        if (r && r.ok) {
          var copia = r.clone();
          caches.open(CACHE_ASSETS).then(function (c) {
            c.put(req, copia);
            if (esImagen) recortar(c, MAX_IMAGENES);
          });
        }
        return r;
      });
    })
  );
});
