# 🛍️ TiendaTV — App Android para la vitrina (/store/)

App Android (sin dependencias, solo WebView del sistema) que muestra la
**Tienda pública de Donde Clau** (`/store/`, existencias en tiempo real)
en una SmartTV, box o tablet con Android.

- **Pantalla siempre encendida** y a pantalla completa (sin barras).
- **Arranca sola** al encender el dispositivo.
- Si se cae la red, **reintenta sola** cada 5 s (y si el navegador interno
  falla tras días encendido, se recrea).
- **Recarga la vitrina cada 10 minutos** para mantener precios y
  existencias frescos.
- **Control remoto**: tecla **MENU** o **R** = recargar.
- Cada mejora de la web se refleja **sin recompilar la app**.

## 🔨 Generar el APK (sin Android Studio ni SDK)

1. Entra a `github.com/Darken03/sistema-erp-donde-claudia` → pestaña **Actions**.
2. Selecciona **APK Tienda TV** → **Run workflow** → rama `master` → **Run**.
3. Espera ~3-5 min → abre la ejecución → **Artifacts** → descarga **TiendaTV-APK**.
4. El archivo baja como `.zip`: descomprímelo y queda **app-debug.apk**.

## 📲 Instalar

1. Pasa el APK por USB (o descárgalo en el dispositivo).
2. **Ajustes → Seguridad → Orígenes desconocidos** (una vez).
3. Abre el APK → **Instalar** → busca **"Tienda Donde Clau"** en el launcher.

> En Samsung (Tizen) o LG (webOS) usa un **Android TV box** en la HDMI.

## ⚙️ Ajustes

| Qué | Dónde |
|---|---|
| URL de la tienda | `app/src/main/res/values/strings.xml` → `tienda_url` |
| Versión | `app/build.gradle` → `versionCode` / `versionName` |
