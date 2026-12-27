package com.dondeclau.erp;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

/**
 * BizMaster ERP — todo el sistema en una app.
 *
 * Carga la raíz del ERP: login la primera vez y de ahí a TODAS las
 * interfaces (POS, administración, reportes, almacén...).
 *
 * - La sesión (cookie) persiste: inicia sesión una sola vez.
 * - Subida de archivos nativa: fotos de productos desde cámara/galería.
 * - Descargas nativas: tickets PDF, listados imprimibles, respaldos.
 * - Botón ATRÁS: retrocede en la app; doble toque para salir.
 * - Pantalla siempre encendida (tablet de caja) y reconexión automática.
 */
public class MainActivity extends Activity {

    private WebView web;
    private ValueCallback<Uri[]> archivoCallback;
    private static final int SUBIR_ARCHIVO = 1001;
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
        // Tablet de caja: que la pantalla no se apague mientras se vende.
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        crearWebView();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void crearWebView() {
        web = new WebView(this);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, int errorCode, String desc, String url) {
                // Sin red: reintentar en 5 s.
                handler.removeCallbacks(reintentar);
                handler.postDelayed(reintentar, 5000);
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                // (API 26+) El WebView murió: recrearlo.
                handler.removeCallbacks(reintentar);
                try {
                    web.destroy();
                } catch (Exception ignored) {
                }
                crearWebView();
                return true;
            }
        });
        // Subir fotos de productos: abrir el selector nativo.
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
        // Descargas nativas: PDF de tickets, listados, respaldos...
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
        web.loadUrl(getString(R.string.erp_url));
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
        // ATRÁS retrocede dentro del ERP; para salir, dos toques seguidos
        // (evita cerrar el POS por accidente en plena venta).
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
        // Guardar la cookie de sesión a disco: la sesión sobrevive a
        // que Android mate la app.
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
