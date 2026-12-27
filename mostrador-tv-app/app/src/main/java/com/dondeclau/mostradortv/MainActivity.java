package com.dondeclau.mostradortv;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

/**
 * Mostrador de Donde Clau para SmartTV / Android TV.
 *
 * - Carga la vista pública /mostrador/ (carrito en vivo + carrusel).
 * - Pantalla siempre encendida y a pantalla completa.
 * - Si se cae la red, reintenta sola cada 5 s.
 * - Arranca al encender la TV (BootReceiver).
 * - Con el control remoto: teclas 1-5 cambian la pantalla que sigue la TV,
 *   tecla MENU o R recarga la página.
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

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // TV del mostrador: nunca apagar la pantalla.
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        crearWebView();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void crearWebView() {
        web = new WebView(this);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, int errorCode, String desc, String url) {
                // Sin red: reintentar en 5 s (el mostrador se recupera solo).
                handler.removeCallbacks(reintentar);
                handler.postDelayed(reintentar, 5000);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return false; // todo dentro del mostrador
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
        cargarUrl();
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("mostrador", MODE_PRIVATE);
    }

    private int pantalla() {
        return prefs().getInt("pantalla", getResources().getInteger(R.integer.mostrador_pantalla_defecto));
    }

    private void cargarUrl() {
        String url = getString(R.string.mostrador_base_url) + "?pantalla=" + pantalla();
        if (web != null) web.loadUrl(url);
    }

    private void setPantalla(int n) {
        prefs().edit().putInt("pantalla", n).apply();
        cargarUrl();
        Toast.makeText(this, "Siguiendo la pantalla " + n, Toast.LENGTH_SHORT).show();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        switch (keyCode) {
            case KeyEvent.KEYCODE_1:
            case KeyEvent.KEYCODE_NUMPAD_1:
                setPantalla(1);
                return true;
            case KeyEvent.KEYCODE_2:
            case KeyEvent.KEYCODE_NUMPAD_2:
                setPantalla(2);
                return true;
            case KeyEvent.KEYCODE_3:
            case KeyEvent.KEYCODE_NUMPAD_3:
                setPantalla(3);
                return true;
            case KeyEvent.KEYCODE_4:
            case KeyEvent.KEYCODE_NUMPAD_4:
                setPantalla(4);
                return true;
            case KeyEvent.KEYCODE_5:
            case KeyEvent.KEYCODE_NUMPAD_5:
                setPantalla(5);
                return true;
            case KeyEvent.KEYCODE_MENU:
            case KeyEvent.KEYCODE_R:
                if (web != null) web.reload();
                return true;
            default:
                return super.onKeyDown(keyCode, event);
        }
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
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
