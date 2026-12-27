# 📺 MostradorTV — App Android para la TV del mostrador

App Android (sin dependencias, solo WebView del sistema) que muestra la vista
pública del **Mostrador de Donde Clau** (`/mostrador/`) en una SmartTV o box
con **Android TV / Google TV**.

- **Pantalla siempre encendida** y a pantalla completa (sin barras).
- **Arranca sola** al encender la TV.
- Si se cae la red, **reintenta sola** cada 5 s (y si el navegador interno
  falla tras días encendido, se recrea).
- **Control remoto**: teclas **1-5** = a qué pantalla del POS sigue esta TV;
  tecla **MENU** o **R** = recargar.
- Cada mejora de la web se refleja en la TV **sin recompilar la app**.

## 🔨 Generar el APK (sin Android Studio ni SDK)

Todo se compila **en la nube de GitHub** (gratis):

1. Entra a `github.com/Darken03/sistema-erp-donde-claudia` → pestaña **Actions**.
2. Selecciona **APK Mostrador TV** → botón **Run workflow** → rama `master` → **Run**.
3. Espera ~3-5 min a que termine (círculo verde).
4. Abre la ejecución → abajo, sección **Artifacts** → descarga **MostradorTV-APK**.
5. El archivo baja como `.zip`: descomprímelo y queda **app-debug.apk**.

## 📲 Instalar en la Android TV

1. Pasa el `app-debug.apk` a un USB (o descárgalo directo en la TV con su navegador).
2. En la TV: **Ajustes → Seguridad y restricciones → Orígenes desconocidos**
   (o "Instalar apps desconocidas") y permite tu explorador de archivos.
3. Abre el APK desde el explorador → **Instalar**.
4. Busca **"Mostrador Donde Clau"** en el launcher de la TV y ábrelo.

> Si la TV es **Samsung (Tizen) o LG (webOS)** no acepta APKs Android:
> usa un **Android TV box** (~$25-40) conectado a su HDMI.

## ⚙️ Ajustes

| Qué | Dónde |
|---|---|
| URL del mostrador | `app/src/main/res/values/strings.xml` → `mostrador_base_url` |
| Pantalla por defecto (1-5) | `mostrador_pantalla_defecto` (o teclas 1-5 del remoto) |
| Versión de la app | `app/build.gradle` → `versionCode` / `versionName` |

Tras cambiar algo, vuelve a **Actions → Run workflow** y descarga el APK nuevo.
