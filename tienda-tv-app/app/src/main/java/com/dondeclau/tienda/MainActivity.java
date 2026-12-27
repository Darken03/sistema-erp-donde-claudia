package com.dondeclau.tienda;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * Tienda web de Donde Clau (/store/) para SmartTV / Android TV o tablet.
 *
 * - Carga la vitrina pública (existencias en tiempo real).
 * - Pantalla siempre encendida y a pantalla completa.
 * - Si se cae la red, reintenta sola cada 5 s.
 * - Arranca al encender el dispositivo (BootReceiver).
 * - Control remoto: tecla MENU o R recarga la tienda.
 * - Recarga completa cada 10 min para mantener la vitrina fresca.
 */
public class MainActivity extends Activity {

    private WebView web;
    private final Handler handler = new Handler();
    private final Runnable reintentar = new Runnable() {
        @Override
        public void run() {
            if (web != null) web.reload();
        }
    };
    private final Runnable refrescoPeriodico = new Runnable() {
        @Override
        public void run() {
            if (web != null) web.reload();
            handler.postDelayed(this, 10 * 60 * 1000L); // cada 10 minutos
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // Pantalla de tienda: nunca apagarse.
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        crearWebView();
        handler.postDelayed(refrescoPeriodico, 10 * 60 * 1000L);
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void crearWebView() {
        web = new WebView(this);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, int errorCode, String desc, String url) {
                // Sin red: reintentar en 5 s.
                handler.removeCallbacks(reintentar);
                handler.postDelayed(reintentar, 5000);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return false; // la navegación interna de la tienda queda dentro
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                // (API 26+) El WebView murió tras días encendido: recrearlo.
                handler.removeCallbacks(reintentar);
                try {
                    web.destroy();
                } catch (Exception ignored) {
                }
                crearWebView();
                return true;
            }
        });
        if (web != null) web.loadUrl(getString(R.string.tienda_url));
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_R) {
            if (web != null) web.reload();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) ocultarBarras();
    }

    private void ocultarBarras() {
        // Pantalla completa inmersiva (compatible de Android 5 hasta los actuales).
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(reintentar);
        handler.removeCallbacks(refrescoPeriodico);
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
