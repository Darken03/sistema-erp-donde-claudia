package com.dondeclau.erp;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.IBinder;
import android.preference.PreferenceManager;
import android.webkit.CookieManager;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Vigila el chat del ERP en segundo plano, AUN CON LA APP CERRADA.
 *
 * - Servicio en primer plano (notificación silenciosa permanente) que
 *   consulta /chat/notificaciones/ cada ~60 s con la cookie de sesión.
 * - Al llegar un mensaje nuevo muestra la notificación flotante con el
 *   tono del dispositivo; al tocarla abre directamente el chat.
 * - Requiere sesión iniciada (la cookie persiste en el dispositivo).
 *   Si la sesión expira reintenta más despacio hasta que el usuario
 *   vuelva a entrar.
 */
public class ChatPollService extends Service {

    private static final String CANAL_SILENTE = "bizm_servicio";
    private static final long INTERVALO_MS = 20L * 1000L;
    private static final long INTERVALO_ERROR_MS = 90L * 1000L;
    private Thread hilo;
    private volatile boolean vivo = true;

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        crearCanalSilencioso();
        // Notificación PERMANENTE invisible: Android la exige mientras el
        // servicio viva, pero la dejamos sin texto ni icono en la barra
        // (canal IMPORTANCE_MIN): solo una línea muda abajo del panel.
        Notification n = construirBase(getApplicationContext(), CANAL_SILENTE,
                "", "", false).build();
        startForeground(2001, n);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        vivo = true;
        if (hilo == null || !hilo.isAlive()) {
            hilo = new Thread(new Runnable() {
                @Override
                public void run() {
                    bucle();
                }
            }, "bizm-chat-poll");
            hilo.start();
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        vivo = false;
        super.onDestroy();
    }

    private void bucle() {
        SharedPreferences prefs = getSharedPreferences("bizm_chat", MODE_PRIVATE);
        String base = getString(R.string.erp_url);
        while (vivo) {
            try {
                long desde = prefs.getLong("desde_id", 0);
                JSONObject d = consultar(base + "chat/notificaciones/?desde_id=" + desde);
                if (d != null && d.optBoolean("hay", false)) {
                    long id = d.optLong("id", 0);
                    String titulo = d.optString("titulo", "Mensaje nuevo");
                    String texto = d.optString("texto", "");
                    mostrarNotificacion(titulo, texto);
                    prefs.edit().putLong("desde_id", id).apply();
                }
                dormir(INTERVALO_MS);
            } catch (Exception e) {
                // Sesión expirada o red caída: reintentar más despacio.
                dormir(INTERVALO_ERROR_MS);
            }
        }
    }

    private JSONObject consultar(String urlStr) throws Exception {
        HttpURLConnection con = (HttpURLConnection) new URL(urlStr).openConnection();
        con.setConnectTimeout(10000);
        con.setReadTimeout(10000);
        String cookies = CookieManager.getInstance().getCookie(urlStr);
        if (cookies != null && !cookies.isEmpty()) {
            con.setRequestProperty("Cookie", cookies);
        }
        con.setRequestProperty("Accept", "application/json");
        int codigo = con.getResponseCode();
        if (codigo != 200) {
            con.disconnect();
            throw new IllegalStateException("HTTP " + codigo);
        }
        BufferedReader lector = new BufferedReader(new InputStreamReader(con.getInputStream()));
        StringBuilder cuerpo = new StringBuilder();
        String linea;
        while ((linea = lector.readLine()) != null) {
            cuerpo.append(linea);
        }
        lector.close();
        con.disconnect();
        return new JSONObject(cuerpo.toString());
    }

    private void mostrarNotificacion(String titulo, String texto) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) return;
        Intent abrir = new Intent(this, MainActivity.class);
        abrir.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        abrir.putExtra("ruta", "/chat/");
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 23) flags |= PendingIntent.FLAG_IMMUTABLE;
        PendingIntent pi = PendingIntent.getActivity(this, 100, abrir, flags);

        Notification.Builder b = (Build.VERSION.SDK_INT >= 26)
                ? new Notification.Builder(this, MainActivity.CANAL_CHAT)
                : new Notification.Builder(this);
        b.setSmallIcon(android.R.drawable.ic_dialog_email)
                .setContentTitle(titulo)
                .setContentText(texto)
                .setContentIntent(pi)
                .setAutoCancel(true)
                .setDefaults(Notification.DEFAULT_SOUND | Notification.DEFAULT_VIBRATE)
                .setCategory(Notification.CATEGORY_MESSAGE);
        if (Build.VERSION.SDK_INT < 26) {
            b.setPriority(Notification.PRIORITY_HIGH);
        }
        nm.notify((int) (System.currentTimeMillis() & 0x7fffffff), b.build());
    }

    private void crearCanalSilencioso() {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel canal = new NotificationChannel(
                    CANAL_SILENTE, "Servicio de mensajes", NotificationManager.IMPORTANCE_MIN);
            canal.setDescription("Mantiene el chat vigilado en segundo plano");
            canal.setSound(null, null);
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) nm.createNotificationChannel(canal);
        }
    }

    private Notification.Builder construirBase(Context ctx, String canal,
                                                String titulo, String texto,
                                                boolean alta) {
        Notification.Builder b = (Build.VERSION.SDK_INT >= 26)
                ? new Notification.Builder(ctx, canal)
                : new Notification.Builder(ctx);
        b.setSmallIcon(android.R.drawable.ic_dialog_email)
                .setContentTitle(titulo)
                .setContentText(texto)
                .setShowWhen(false)
                .setOngoing(true);
        if (!alta && Build.VERSION.SDK_INT < 26) {
            b.setPriority(Notification.PRIORITY_MIN);
        }
        return b;
    }

    private void dormir(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }
}
