package com.dondeclau.erp;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * BizMaster ERP — todo el sistema en una app, con notificaciones del chat.
 *
 * - Carga la raíz del ERP: login la primera vez y de ahí a TODAS las
 *   interfaces (POS, administración, reportes, chat...).
 * - Sesión persistente (cookie guardada a disco al pausar).
 * - Subida de archivos nativa (fotos de productos) y descargas nativas.
 * - Notificaciones flotantes del chat con el TONO POR DEFECTO del
 *   dispositivo: el JS de la web llama a BizMasterApp.notificar(...) al
 *   detectar mensajes nuevos; la app muestra la notificación (heads-up,
 *   sonido y vibración) y al tocarla abre directamente /chat/.
 * - Botón ATRÁS: retrocede en el ERP; doble toque para salir.
 * - Pantalla siempre encendida y reconexión automática.
 */
public class MainActivity extends Activity {

    public static final String CANAL_CHAT = "bizm_chat";
    private static final String OFFLINE_URL = "file:///android_asset/offline/index.html";
    private WebView web;
    private ValueCallback<Uri[]> archivoCallback;
    private static final int SUBIR_ARCHIVO = 1001;
    private static final int PERMISO_NOTIF = 2001;
    private long atrasPresionado = 0;
    private boolean modoEmergencia = false;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable reintentar = new Runnable() {
        @Override
        public void run() {
            // En modo emergencia el propio POS offline vigila el servidor
            // cada 20 s y sincroniza: no recargamos la página local.
            if (web != null && !modoEmergencia) web.reload();
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        crearCanalNotificaciones();
        pedirPermisoNotificaciones();
        crearWebView(getIntent());
        iniciarServicioChat();
    }

    /** Vigila el chat en segundo plano (notifica aun con la app cerrada). */
    private void iniciarServicioChat() {
        try {
            Intent svc = new Intent(this, ChatPollService.class);
            if (Build.VERSION.SDK_INT >= 26) {
                startForegroundService(svc);
            } else {
                startService(svc);
            }
        } catch (Exception ignored) {
        }
        pedirExcepcionBateria();
    }

    /**
     * Xiaomi/Huawei/similar MATAN servicios en segundo plano por ahorro
     * de batería: sin esta excepción las notificaciones dejan de llegar.
     * Pide al usuario (una vez) excluir la app del optimizador.
     */
    private void pedirExcepcionBateria() {
        try {
            if (Build.VERSION.SDK_INT >= 23) {
                android.os.PowerManager pm =
                        (android.os.PowerManager) getSystemService(POWER_SERVICE);
                String paquete = getPackageName();
                if (pm != null && !pm.isIgnoringBatteryOptimizations(paquete)) {
                    Intent intent = new Intent(
                            android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                            android.net.Uri.parse("package:" + paquete));
                    startActivity(intent);
                }
            }
        } catch (Exception ignored) {
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        crearWebView(intent);
    }

    private void crearCanalNotificaciones() {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel canal = new NotificationChannel(
                    CANAL_CHAT, "Mensajes del negocio", NotificationManager.IMPORTANCE_HIGH);
            canal.setDescription("Mensajes del chat entre administrador y cajeras");
            // Tono por defecto del dispositivo + vibra: notificación flotante
            // tipo WhatsApp (IMPORTANCE_HIGH = heads-up).
            canal.setSound(Settings.System.DEFAULT_NOTIFICATION_URI, null);
            canal.enableVibration(true);
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) nm.createNotificationChannel(canal);
        }
    }

    private void pedirPermisoNotificaciones() {
        if (Build.VERSION.SDK_INT >= 33 &&
                checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                        != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, PERMISO_NOTIF);
        }
    }

    /** Puente llamado desde la web del chat para mostrar una notificación nativa. */
    private class PuenteJS {
        @JavascriptInterface
        public void notificar(String titulo, String mensaje, String ruta) {
            try {
                mostrarNotificacion(titulo, mensaje, ruta);
            } catch (Exception ignored) {
            }
        }
    }

    /**
     * Puente del POS de emergencia (assets/offline/index.html).
     * Hace las peticiones HTTP en NATIVO para evitar CORS de file://
     * y para reenviar la cookie de sesión + X-CSRFToken del servidor.
     * Si el PRINCIPAL cae, el respaldo (dondeclau.pythonanywhere.com)
     * se usa SOLO para LEER catálogo/precios: jamás se envían ventas
     * al secundario (evita divergencia de BD y ventas duplicadas).
     * Los métodos @JavascriptInterface se ejecutan en hilo de fondo:
     * NUNCA tocar la WebView aquí, salvo en irAlServidor() vía handler.
     */
    private class PosOfflineBridge {
        @JavascriptInterface
        public String ping() {
            String r = httpServidor("GET", "pos/ping/", null);
            if (r.contains("\"ok\"") && r.contains("true")) return "OK";
            // Principal caído: verificar que el respaldo esté al día.
            String b = httpRespaldo("GET", "health/", null);
            if (b.contains("\"ok\"") && b.contains("true")) return "BACKUP";
            return "";
        }

        @JavascriptInterface
        public String getJson(String path) {
            if (path == null || !path.startsWith("/")) return errorJson("Ruta inválida");
            String r = httpServidor("GET", path.substring(1), null);
            if (!r.contains("\"__error\"")) return r;
            // Fallback SOLO de lectura: catálogo desde el servidor de respaldo.
            if (path.equals("/pos/catalogo/")) {
                String b = httpRespaldo("GET", "catalogo/", null);
                if (!b.contains("\"__error\"")) return b;
            }
            return r;
        }

        @JavascriptInterface
        public String postJson(String path, String json) {
            if (path == null || !path.startsWith("/")) return errorJson("Ruta inválida");
            // NUNCA reenviar ventas al respaldo: quedan en la cola local
            // hasta que vuelva el servidor principal y se sincronizan con
            // offline_id idempotente.
            return httpServidor("POST", path.substring(1), json);
        }

        @JavascriptInterface
        public String getInfo() {
            String cajera = getSharedPreferences("bizm_pos", MODE_PRIVATE)
                    .getString("cajera", "");
            int versionCode = 0;
            String versionName = "";
            try {
                android.content.pm.PackageInfo pi = getPackageManager()
                        .getPackageInfo(getPackageName(), 0);
                versionCode = pi.versionCode;
                versionName = pi.versionName;
            } catch (Exception ignored) {
            }
            return "{\"cajera\":\"" + escaparJson(cajera)
                    + "\",\"versionCode\":" + versionCode
                    + ",\"versionName\":\"" + escaparJson(versionName) + "\"}";
        }

        @JavascriptInterface
        public void irAlServidor() {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    modoEmergencia = false;
                    crearWebView(null);
                }
            });
        }
    }

    private String errorJson(String msg) {
        return "{\"__error\":\"" + escaparJson(msg) + "\",\"status\":0}";
    }

    private String escaparJson(String s) {
        if (s == null) return "";
        return s.replace("\\", "\\\\").replace("\"", "\\\"")
                .replace("\n", " ").replace("\r", " ");
    }

    private String extraerCookie(String cookies, String nombre) {
        if (cookies == null) return null;
        String busca = nombre + "=";
        for (String trozo : cookies.split(";")) {
            String c = trozo.trim();
            if (c.startsWith(busca)) return c.substring(busca.length()).trim();
        }
        return null;
    }

    /** Petición HTTP al ERP con cookies de sesión y CSRF (sin librerías). */
    private String httpServidor(String metodo, String ruta, String json) {
        return httpAUrl(getString(R.string.erp_url), metodo, ruta, json);
    }

    /** Petición HTTP al servidor de respaldo (solo lectura, sin cookies). */
    private String httpRespaldo(String metodo, String ruta, String json) {
        return httpAUrl(getString(R.string.backup_url), metodo, ruta, json);
    }

    private String httpAUrl(String base, String metodo, String ruta, String json) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(base + ruta);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod(metodo);
            conn.setConnectTimeout(6000);
            conn.setReadTimeout(12000);
            conn.setInstanceFollowRedirects(false);
            String cookies = CookieManager.getInstance().getCookie(base);
            if (cookies != null) conn.setRequestProperty("Cookie", cookies);
            if ("POST".equals(metodo)) {
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                conn.setRequestProperty("X-Requested-With", "XMLHttpRequest");
                String csrf = extraerCookie(cookies, "csrftoken");
                if (csrf != null) conn.setRequestProperty("X-CSRFToken", csrf);
                byte[] cuerpo = (json == null ? "{}" : json).getBytes(StandardCharsets.UTF_8);
                OutputStream os = conn.getOutputStream();
                os.write(cuerpo);
                os.flush();
                os.close();
            }
            int code = conn.getResponseCode();
            InputStream is = (code >= 200 && code < 300)
                    ? conn.getInputStream() : conn.getErrorStream();
            StringBuilder sb = new StringBuilder();
            if (is != null) {
                BufferedReader br = new BufferedReader(
                        new InputStreamReader(is, StandardCharsets.UTF_8));
                String linea;
                while ((linea = br.readLine()) != null) sb.append(linea).append('\n');
                br.close();
            }
            String texto = sb.toString().trim();
            if (code >= 200 && code < 300) {
                return texto.isEmpty() ? "{}" : texto;
            }
            return "{\"__error\":\"HTTP " + code + "\",\"status\":" + code + "}";
        } catch (Exception e) {
            return errorJson(e.getMessage() == null ? "Sin conexión" : e.getMessage());
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void mostrarNotificacion(String titulo, String mensaje, String ruta) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) return;
        Intent abrir = new Intent(this, MainActivity.class);
        abrir.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        abrir.putExtra("ruta", (ruta == null || ruta.isEmpty()) ? "/chat/" : ruta);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 23) flags |= PendingIntent.FLAG_IMMUTABLE;
        PendingIntent pi = PendingIntent.getActivity(this, 100, abrir, flags);

        Notification.Builder b = (Build.VERSION.SDK_INT >= 26)
                ? new Notification.Builder(this, CANAL_CHAT)
                : new Notification.Builder(this);
        b.setSmallIcon(android.R.drawable.ic_dialog_email)
                .setContentTitle(titulo == null ? "Mensaje nuevo" : titulo)
                .setContentText(mensaje == null ? "" : mensaje)
                .setContentIntent(pi)
                .setAutoCancel(true)
                .setDefaults(Notification.DEFAULT_SOUND | Notification.DEFAULT_VIBRATE)
                .setCategory(Notification.CATEGORY_MESSAGE);
        if (Build.VERSION.SDK_INT < 26) {
            b.setPriority(Notification.PRIORITY_HIGH);
        }
        nm.notify((int) (System.currentTimeMillis() & 0x7fffffff), b.build());
    }

    private String urlInicial(Intent intent) {
        String base = getString(R.string.erp_url);
        try {
            String ruta = (intent != null) ? intent.getStringExtra("ruta") : null;
            if (ruta != null && ruta.startsWith("/")) {
                return base + ruta.substring(1);
            }
        } catch (Exception ignored) {
        }
        return base;
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void crearWebView(Intent intent) {
        if (web != null) {
            try {
                web.destroy();
            } catch (Exception ignored) {
            }
        }
        web = new WebView(this);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        web.addJavascriptInterface(new PuenteJS(), "BizMasterApp");
        web.addJavascriptInterface(new PosOfflineBridge(), "PosOfflineBridge");
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, int errorCode, String desc, String url) {
                handler.removeCallbacks(reintentar);
                // Solo fallos de la página principal (no imágenes sueltas).
                boolean principal = (url == null || url.equals(view.getUrl())
                        || url.equals(urlInicial(getIntent())));
                if (!principal) return;
                if (!modoEmergencia) {
                    // Sin servidor: carga el POS de emergencia incluido en el APK.
                    modoEmergencia = true;
                    handler.post(new Runnable() {
                        @Override public void run() {
                            if (web != null) web.loadUrl(OFFLINE_URL);
                        }
                    });
                }
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                handler.removeCallbacks(reintentar);
                try {
                    web.destroy();
                } catch (Exception ignored) {
                }
                crearWebView(null);
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (archivoCallback != null) {
                    archivoCallback.onReceiveValue(null);
                }
                archivoCallback = callback;
                try {
                    startActivityForResult(params.createIntent(), SUBIR_ARCHIVO);
                } catch (Exception e) {
                    archivoCallback = null;
                    Toast.makeText(MainActivity.this, "No se pudo abrir el selector de archivos",
                            Toast.LENGTH_SHORT).show();
                    return false;
                }
                return true;
            }
        });
        web.setDownloadListener((url, userAgent, contentDisposition, mimetype, contentLength) -> {
            try {
                DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                req.setMimeType(mimetype);
                String cookies = CookieManager.getInstance().getCookie(url);
                if (cookies != null) {
                    req.addRequestHeader("cookie", cookies);
                }
                req.addRequestHeader("User-Agent", userAgent);
                req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                String nombre = URLUtil.guessFileName(url, contentDisposition, mimetype);
                req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, nombre);
                DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                dm.enqueue(req);
                Toast.makeText(MainActivity.this, "Descargando " + nombre, Toast.LENGTH_SHORT).show();
            } catch (Exception e) {
                Toast.makeText(MainActivity.this, "No se pudo descargar el archivo",
                        Toast.LENGTH_SHORT).show();
            }
        });
        web.loadUrl(urlInicial(intent));
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode != SUBIR_ARCHIVO) {
            super.onActivityResult(requestCode, resultCode, data);
            return;
        }
        if (archivoCallback == null) {
            return;
        }
        Uri[] resultados = null;
        if (resultCode == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                int n = data.getClipData().getItemCount();
                resultados = new Uri[n];
                for (int i = 0; i < n; i++) {
                    resultados[i] = data.getClipData().getItemAt(i).getUri();
                }
            } else if (data.getData() != null) {
                resultados = new Uri[]{data.getData()};
            }
        }
        archivoCallback.onReceiveValue(resultados);
        archivoCallback = null;
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
            return;
        }
        long ahora = System.currentTimeMillis();
        if (ahora - atrasPresionado > 2000) {
            atrasPresionado = ahora;
            Toast.makeText(this, "Pulsa ATRÁS otra vez para salir", Toast.LENGTH_SHORT).show();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onPause() {
        try {
            CookieManager.getInstance().flush();
        } catch (Exception ignored) {
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(reintentar);
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
