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
    private WebView web;
    private ValueCallback<Uri[]> archivoCallback;
    private static final int SUBIR_ARCHIVO = 1001;
    private static final int PERMISO_NOTIF = 2001;
    private long atrasPresionado = 0;
    private final Handler handler = new Handler();
    private final Runnable reintentar = new Runnable() {
        @Override
        public void run() {
            if (web != null) web.reload();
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
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, int errorCode, String desc, String url) {
                handler.removeCallbacks(reintentar);
                handler.postDelayed(reintentar, 5000);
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
