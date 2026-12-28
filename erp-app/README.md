# 📱 BizMaster ERP — TODO el sistema en una app Android

App Android que envuelve el **ERP completo de Donde Clau**: arranca en el
**login** y de ahí accedes a **todas las interfaces** — Punto de Venta,
Dashboard, Productos, Categorías (incluidas las de la tienda), Deudores,
Arqueos, Ganancias, Almacén, Recepciones, Configuración y más.

Sin dependencias externas: WebView del sistema + sesión persistente.

## ✨ Qué hace distinta a esta app

- **Sesión que persiste**: inicias sesión UNA vez; la cookie se guarda a
  disco y sobrevive a reinicios de la app y del dispositivo.
- **Subida de archivos nativa**: al cambiar la foto de un producto se abre
  el selector de Android (galería o cámara).
- **Descargas nativas**: tickets PDF, listados imprimibles y respaldos van
  a la carpeta **Descargas** con notificación del sistema.
- **Notificaciones del chat**: al llegar un mensaje nuevo aparece una
  notificación flotante (heads-up) con el **tono por defecto del
  dispositivo** y vibración; al tocarla abre directamente el chat.
  Android 13+ pide permiso de notificaciones la primera vez.
- **Firma estable**: usa una clave propia incluida en el repo, así que las
  actualizaciones se instalan **encima** de la app anterior sin desinstalar
  ni perder la sesión.
- **ATRÁS inteligente**: retrocede dentro del sistema (menús, POS); para
  salir hay que pulsarlo dos veces — no se cierra el POS por accidente.
- **Pantalla siempre encendida** (pensado para la tablet de caja) y
  reconexión automática si se cae la red.
- **Todo el sistema, siempre actualizado**: cada mejora que hagamos en la
  web se refleja en la app sin recompilar nada.

## 🔨 Generar el APK (sin Android Studio ni SDK)

1. Repo → pestaña **Actions** → **APK BizMaster ERP** → **Run workflow** →
   rama `master` → **Run** (~3-5 min).
2. Abre la ejecución → **Artifacts** → descarga **BizMasterERP-APK**.
3. Descomprime el `.zip`: dentro queda **app-debug.apk**.

## 📲 Instalación

1. Pasa el APK al teléfono/tablet (USB o descarga directa).
2. **Ajustes → Seguridad → Orígenes desconocidos** (una vez).
3. Abre el APK → **Instalar** → busca **"BizMaster ERP"** con el logo.

Al abrirla: **inicia sesión** con tu usuario del sistema y quedarás
logueado.

## 💡 Recomendaciones de uso

- Ideal en **tablets** (el POS y la administración están pensados para
  pantallas grandes; en teléfonos funciona con la vista móvil).
- Requiere un Android con **WebView/Chrome actualizado** (cualquier
  equipo con Play Store al día).
- Si la sesión expira, vuelve a aparecer el login: solo inicia sesión
  de nuevo.

## ⚙️ Ajustes

| Qué | Dónde |
|---|---|
| URL del ERP | `app/src/main/res/values/strings.xml` → `erp_url` |
| Versión | `app/build.gradle` → `versionCode` / `versionName` |
