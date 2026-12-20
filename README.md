# VIDEOFACTORY

> English version: [README.en.md](README.en.md)

Aplicación de escritorio + pipeline en Python/FFmpeg para crear vídeos con voz, imágenes y subtítulos.
Es un **esqueleto neutro y reutilizable** para cualquier temática (cocina, historia, tutoriales, motivación, fe…):

- **Vídeos largos 16:9** (1920×1080) para YouTube.
- **Shorts 9:16** (1080×1920).
- Voz TTS neuronal (Edge TTS gratis por defecto; ElevenLabs/OpenAI opcionales), imágenes fijas o GIF animados, subtítulos quemados, música de fondo opcional, audio maestro normalizado (−16 LUFS) y metadata lista para YouTube.
- **Ayuda integrada** (botón «Ayuda» o tecla F1), **vista previa** de los vídeos generados con reproducción y metadata, y **subida opcional a YouTube** desde la propia app.
- Perfil de voz **«Voz neutra (español)»** por defecto; el perfil `religioso` queda como ejemplo opcional para contenido de fe.
- **Nuevo diseño**: cuatro temas visuales — «píxel» (claro), «CRT» (oscuro), «cristal» (azul hielo) y «aero» (azul brillante 2008 con fondo de cristal y tarjetas redondeadas) — elegibles con el botón del encabezado («Modo claro / Modo oscuro / Modo cristal / Modo Aero», en ciclo; la elección se recuerda entre sesiones).
- **Botón «Limpiar» en cada apartado**: en Datos, Narración, Imágenes y GIFs, Opciones y Registro.
- **Voz por vídeo**: en la sección Narración hay selector «Voz» (voces de Edge TTS en español) y botón «Probar voz»; la elección se guarda en el guion solo para ese vídeo. También se admiten campos opcionales `voice`, `rate` y `pitch` en el JSON del guion para sobrescribir voz/velocidad/tono del perfil.

## 1. App de escritorio (lo más fácil)

**Con el `.exe` portable (recomendado para el usuario final):**

1. Usa la carpeta `dist/VIDEOFACTORY/` (o el `.zip` `dist/VIDEOFACTORY_portable.zip`).
2. Descomprímela en una carpeta con permisos de escritura (Escritorio, Documentos…).
3. Doble clic en **`VIDEOFACTORY.exe`**. No requiere instalar Python, VS Code ni FFmpeg: todo va incluido.

**Desde el repositorio (desarrollo):**

```powershell
.\iniciar_app.bat            # abre la app sin consola (pythonw)
.\iniciar_app_debug.bat      # abre la app mostrando la consola (para depurar)
```

Uso de la ventana:

1. Escribe el **título** y la **narración**. Separa las escenas con una línea en blanco; si escribes un solo bloque, las frases se agrupan de 2 en 2.
2. Elige **Vídeo horizontal 16:9** o **Short vertical 9:16**, el perfil de voz (por defecto `generico`: «Voz neutra»), la voz, la velocidad/tono y si quieres subtítulos quemados (con su tamaño y color).
3. Añade **imágenes o GIF** (se usan en orden; si hay más escenas que imágenes, se repiten en bucle). Puedes reordenarlas arrastrando las filas.
4. Opcionalmente activa **Música de fondo** y ajusta su volumen (dB), y cambia las pausas entre frases/escenas.
5. Opcionalmente, en **5 · YOUTUBE (OPCIONAL)**, pulsa **«Conectar cuenta…»**, elige la privacidad y marca **«Subir a YouTube al terminar»**.
6. Pulsa **«Generar vídeo»**. Al terminar se abre la ventana **Mis vídeos / Vista previa** con el vídeo seleccionado.

Mientras se genera verás el **progreso real** (voz, audio maestro y render) y podrás pulsar **«Cancelar»** para detenerlo sin dejar un vídeo a medias. **«Añadir a cola»** encola el proyecto actual para generarlo después. La app **guarda un borrador automático** y lo recupera al reabrir; **«Nuevo»** empieza de cero.

En cada apartado hay un botón **«Limpiar»**: en **Datos** restablece título, formato y perfil; en **Narración** vacía el texto (Ctrl+Z dentro del recuadro permite recuperarlo); en **Imágenes y GIF** quita todas; en **Opciones** restablece música, volumen, AMF y pausas; en **YOUTUBE (OPCIONAL)** desmarca el envío al terminar; en **Registro** vacía el registro.

En **Narración** también hay selector **«Voz»** (voces de Edge TTS en español) y botón **«Probar voz»** para escuchar una muestra de la voz elegida. La elección se guarda en el guion solo para ese vídeo.

Botones siempre disponibles:

- **Ayuda · F1** (también F1 en cualquier momento): guía integrada paso a paso (uso, formatos, perfiles, YouTube, problemas frecuentes, cómo adaptar la app a otra temática).
- **Mis vídeos / Vista previa**: lista de todos los vídeos de `output/` con miniatura, duración, metadata (`youtube.txt`) y botones para **Reproducir**, **Abrir carpeta**, **Copiar metadata**, **Subir a YouTube** y **Abrir en YouTube**.
- **Carpeta de vídeos**: abre el Explorador en `output/` (con el último vídeo seleccionado si ya existe).

La app copia los archivos elegidos a `assets/<perfil>/`, guarda el guion en `input_scripts/<slug>.json`, renderiza en `output/<slug>/` y escribe la metadata de YouTube. Todo lo que crea queda en la misma carpeta que `VIDEOFACTORY.exe` (en desarrollo, en la raíz del repo). No la ejecutes desde dentro del `.zip` ni la pongas en `Archivos de programa` (necesita escribir a su lado).

### Subir vídeos a YouTube (opcional)

La app usa la **API oficial de YouTube Data API v3** con OAuth2 de escritorio (bucle local + navegador). Se configura una sola vez:

1. En [Google Cloud Console](https://console.cloud.google.com/) crea un proyecto y habilita **YouTube Data API v3**.
2. En **Pantalla de consentimiento de OAuth** elige tipo **Externo**, pon un nombre y tu correo, y añade tu cuenta de YouTube en **Usuarios de prueba** (si la app queda en modo «Prueba», la autorización puede caducar a los 7 días; basta volver a pulsar «Conectar cuenta…»).
3. En **Credenciales** → **Crear credenciales** → **ID de cliente de OAuth** elige **Aplicación de escritorio** y descarga el JSON.
4. En la app: **5 · YOUTUBE (OPCIONAL) → «Conectar cuenta…»** → elige ese JSON (se guarda como `youtube_client_secret.json` junto al `.exe`) → se abre el navegador → inicia sesión y acepta. El estado pasa a **«conectada»**.
5. Marca **«Subir a YouTube al terminar»** antes de generar, o sube cualquier vídeo ya creado desde **Mis vídeos → Subir a YouTube**.

Detalles:

- El token se guarda solo en `.youtube_token.json` (local, ignorado por git). Nunca se muestran claves ni tokens en la interfaz ni en los logs. «Desconectar» borra el token local.
- La subida es **resumible** (bloques de 4 MiB con reintentos y renovación de token), con progreso en el Registro y en la barra de estado. Al terminar, el enlace se guarda en `youtube.json` y `youtube.txt` (`ENLACE YOUTUBE`).
- Privacidad: **Privado** (por defecto), **No listado** o **Público**. Los proyectos de API sin auditoría de Google pueden dejar en privado un vídeo subido como «Público»; si ocurre, publícalo desde YouTube Studio.
- Cuota orientativa: 10.000 unidades/día por proyecto; cada subida consume ~1.600, es decir, unos 6 vídeos al día.
- Alternativa sin credenciales: también se puede usar `YOUTUBE_CLIENT_ID` y `YOUTUBE_CLIENT_SECRET` en `.env`.
- CLI: `python youtube_uploader.py --status | --connect | --disconnect`, `python youtube_uploader.py --client-secret <ruta.json>`, y `python youtube_uploader.py output\<slug> --privacy private|unlisted|public`.

### Reconstruir el `.exe`

Requisitos: FFmpeg/ffprobe en el `PATH` (se copian al paquete) y dependencias de desarrollo:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe build_exe.py            # crea dist\VIDEOFACTORY\
.\.venv\Scripts\python.exe build_exe.py --skip-build --zip   # además crea el .zip
```

Resultado: `dist/VIDEOFACTORY/VIDEOFACTORY.exe` + `_internal/` + `ffmpeg/bin/{ffmpeg,ffprobe}.exe` + `LEEME.txt`.

Diagnóstico del ejecutable empaquetado (sin ventana):

```powershell
.\dist\VIDEOFACTORY\VIDEOFACTORY.exe --self-test                  # escribe self_test.txt
.\dist\VIDEOFACTORY\VIDEOFACTORY.exe --run-script input_scripts\salmo91.json   # escribe cli_run.log
```

## 2. Línea de comandos (CLI)

```powershell
# Validar todos los guiones sin sintetizar ni renderizar
.\.venv\Scripts\python.exe main.py --dry-run

# Procesar un guion (nombre, prefijo o ruta)
.\.venv\Scripts\python.exe main.py videolargo

# Procesar todos los guiones de input_scripts/ (los inválidos se reportan y se saltan)
.\.venv\Scripts\python.exe main.py

# Reutilizar voice_master.wav/voice.mp3, timeline.json y cues; regenera ASS/SRT y renderiza
.\.venv\Scripts\python.exe main.py videolargo --skip-tts

# Opciones: sin AMF, sin subtítulos quemados, sin música, sin caché TTS, otra carpeta de salida
.\.venv\Scripts\python.exe main.py videolargo --no-amf --no-subs --no-music --no-cache --out-dir C:\temp\pruebas

# Sustituir imágenes ausentes por el pool (comportamiento antiguo; por defecto es error)
.\.venv\Scripts\python.exe main.py videolargo --allow-image-fallback
```

Subida a YouTube por CLI (`youtube_uploader.py`):

```powershell
.\.venv\Scripts\python.exe youtube_uploader.py --status          # ¿credenciales y cuenta conectadas?
.\.venv\Scripts\python.exe youtube_uploader.py --connect         # abre el navegador (OAuth)
.\.venv\Scripts\python.exe youtube_uploader.py output\mi_video   # sube el MP4 de esa carpeta
.\.venv\Scripts\python.exe youtube_uploader.py output\mi_video --privacy unlisted
.\.venv\Scripts\python.exe youtube_uploader.py --disconnect      # borra el token local
```

`--skip-tts` exige un `timeline.json` con `cues` (generado por esta versión); si el timeline es antiguo, vuelve a generar sin `--skip-tts`.

## 3. Requisitos de desarrollo

- Windows con Python 3.14 (`.venv` incluida en el proyecto).
- FFmpeg/ffprobe en `PATH` (probado con FFmpeg 9.1 full build: `libx264`, `h264_amf`, `libass`, `zoompan`, `libmp3lame`, `aac`). Si existen `ffmpeg/bin/ffmpeg.exe` junto a la app o en el repo, se usan automáticamente.
- Fuente `Georgia` instalada en Windows (la usan los subtítulos ASS).
- Dependencias fijadas en `requirements.txt` / `requirements-dev.txt`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### Configuración y claves

- Copia `.env.example` a `.env` y rellena solo las claves que uses (en la app empaquetada, `.env` va junto al `.exe`).
- `python-dotenv` **no sobrescribe** variables ya definidas en Windows. Si tienes una variable antigua a nivel Usuario (por ejemplo `ELEVENLABS_API_KEY`), actualízala o bórrala allí; un `.env` nuevo no la reemplazará.
- Los perfiles viven en `profiles/<nombre>.json` y los guiones en `input_scripts/*.json`. Por defecto se usa `generico` (voz neutra Edge TTS, sin claves). `religioso` es un perfil opcional de ejemplo con sus propios textos de YouTube.
- Para YouTube: `youtube_client_secret.json` (el JSON de cliente OAuth de Google) y `.youtube_token.json` se guardan junto al `.exe` (o en la raíz del repo en desarrollo). Ambos están en `.gitignore`; no los compartas.

## 4. Flujo de audio, subtítulos y vídeo

1. **Validación previa** (`validation.py`): perfil, guion, formato, animaciones, imágenes, música, pausas y campos de metadata. Acepta UTF-8 con BOM. Los errores se muestran juntos y con contexto.
2. **TTS robusto** (`tts_provider.py`):
   - Cadena de proveedores: `tts_provider` del perfil y, si falla, `tts_fallback` (por defecto `["edge"]` si el primario no es Edge; `[]` desactiva el fallback).
   - Errores interpretados (p. ej. `quota_exceeded` de ElevenLabs → «sin créditos o cuota agotada»), claves redactadas en logs.
   - Reintentos solo en 429/5xx/red (`tts_max_attempts`, por defecto 3); los errores no reintentables (401/cuota) pasan directo al fallback.
   - Si el primario falla en un vídeo, se desactiva para las frases siguientes; la caché se consulta antes.
   - Caché de frases en `cache/tts/` (clave = proveedor + texto + parámetros); `--no-cache` la desactiva.
3. **Audio maestro** (`main.py`):
   - Voz frase a frase → WAV 48 kHz estéreo; pausas configurables entre frases (0,30 s) y escenas (0,55 s).
   - EQ del perfil + compresor + `loudnorm` de **2 pasadas** al objetivo (`loudness_lufs` −16 LUFS, `true_peak_db` −1,5 dBTP).
   - Salidas: `voice_master.wav` (el que usa el render) y `voice.mp3` 192 kbps para compatibilidad.
4. **Subtítulos** (`main.py`):
   - Se generan `subs.srt` y `subs.ass`. El render quema **solo `subs.ass`**.
   - `PlayResX/PlayResY` = resolución real, fuente Georgia, contorno 3, sombra 1,5, `WrapStyle: 2`.
   - Zonas seguras por formato: en 9:16 los subtítulos quedan por encima de la zona de botones/descripción de Shorts; en 16:9 centrados abajo. Las frases largas se dividen en varios `cues` proporcionales a su duración (máx. 2 líneas en 16:9, 3 en 9:16).
5. **Render** (`render_with_ffmpeg`):
   - Una entrada por escena (imagen fija con `zoompan`/`scale`/`crop`, GIF en bucle), `concat`, oscurecido suave, `yuv420p` rango TV.
   - Música opcional: se repite en bucle, se recorta a la duración de la voz, se normaliza a −18 LUFS, se aplica `music_volume_db` y fades de entrada/salida, y se mezcla con `amix` sin renormalizar.
   - `h264_amf` con bitrate limitado (6/8/12 Mbps según resolución) y fallback automático a `libx264` (`veryfast`, CRF 23) si falla.
   - Audio final AAC 192 kbps, 48 kHz, estéreo. `-movflags +faststart`. Comando completo en `render.log`.
6. **Metadata YouTube** (`metadata.py`): escribe `youtube.json` y `youtube.txt` con título (≤100 caracteres; añade `#Shorts` en vertical), descripción con extracto de la narración y llamada a la acción, hashtags, etiquetas (≤500 caracteres, sin duplicados ni distinguir acentos), `made_for_kids`, idioma y categoría. Los textos salen del perfil (`youtube_tags`, `youtube_hashtags`, `youtube_cta`, `youtube_excerpt_prefix`, `youtube_category_id`) o del guion (`description`, `tags`, `hashtags`); si no se definen, se usan valores neutros (`#video`, `#contenido`, «Suscríbete al canal para ver más vídeos.», categoría 22).
7. **Subida a YouTube** (`youtube_uploader.py`): opcional y desacoplada del render. OAuth2 de escritorio con PKCE y navegador, token local con refresco automático, subida resumible con reintentos y registro del enlace en `youtube.json` / `youtube.txt`.

### Salida

Carpeta `output/<slug>/`:

| Archivo | Contenido |
|---|---|
| `<slug>.mp4` | Vídeo final con voz, música y subtítulos |
| `voice_master.wav` / `voice.mp3` | Voz maestra 48 kHz estéreo normalizada |
| `subs.ass` / `subs.srt` | Subtítulos (ASS es el que se quema) |
| `timeline.json` | Escenas, `cues`, duración de voz, música usada; se reutiliza con `--skip-tts` |
| `youtube.json` / `youtube.txt` | Metadata para YouTube Studio (y enlace si se subió) |
| `render.log` | Comando FFmpeg, intentos y salida del render |

## 5. Esquema de guion

Todos los campos nuevos son opcionales; el mínimo es `profile`, `scenes` (con `narration`, `image_file` y `animation`) y el formato.

```json
{
  "slug": "receta_pasta_rapida",
  "title": "Receta de pasta rápida y fácil",
  "profile": "generico",
  "mode": "long",
  "aspect_ratio": "16:9",
  "resolution": "1920x1080",
  "subtitles": true,
  "description": "Texto opcional para la descripción de YouTube.",
  "tags": ["recetas", "cocina fácil"],
  "hashtags": ["#recetas", "#cocina"],
  "made_for_kids": false,
  "language": "es",
  "pause_between_phrases": 0.30,
  "pause_between_scenes": 0.55,
  "music_file": "assets/generico/music/fondo.mp3",
  "music_volume_db": -14,
  "music_fade_in": 2.0,
  "music_fade_out": 3.0,
  "scenes": [
    {
      "id": 1,
      "narration": "Texto de la escena.",
      "image_file": "receta_pasta_01.jpg",
      "animation": "slow_zoom_in"
    }
  ]
}
```

- `aspect_ratio`: `"16:9"` o `"9:16"`. `resolution` debe ser coherente y con dimensiones pares. `mode` (`"long"`/`"short"`) es opcional y debe concordar con la orientación.
- `slug`: si falta se usa el nombre del archivo; el directorio de salida usa el slug saneado.
- `subtitles` debe ser booleano (`true`/`false`).
- `profile` debe existir en `profiles/`.
- `animation`: `subtle_breathing_zoom`, `slow_zoom_in`, `slow_zoom_out`, `slow_pan_right`, `gentle_drift_up`. En GIF se ignora y se reproduce el bucle del GIF.
- Imágenes en `assets/<profile>/images/` (coincidencia exacta o sin distinguir mayúsculas). Si falta alguna, falla con error claro salvo `--allow-image-fallback`.
- `music_file`: ruta absoluta o relativa a la raíz de datos del proyecto. `music_volume_db` ∈ [−40, 0] (por defecto −14), fades ∈ [0, 15] s (2 y 3 por defecto).
- Pausas ∈ [0, 5] s (0,30 y 0,55 por defecto).
- `description`, `tags`, `hashtags`, `made_for_kids`, `language`: alimentan la metadata de YouTube.

### Perfil (`profiles/<nombre>.json`)

```json
{
  "display_name": "Voz neutra (español)",
  "description": "Perfil neutro para cualquier temática.",
  "tts_provider": "edge",
  "voice": "es-CO-GonzaloNeural",
  "rate": "-5%",
  "pitch": "-3Hz",
  "audio_eq": "bass=g=4:f=110:w=0.65,treble=g=-2:f=4200:w=0.8",
  "tts_fallback": ["edge"],
  "tts_max_attempts": 3,
  "loudness_lufs": -16,
  "true_peak_db": -1.5,
  "youtube_category_id": "22",
  "youtube_tags": ["recetas", "cocina fácil"],
  "youtube_hashtags": ["#recetas", "#cocina"],
  "youtube_cta": "Suscríbete para más recetas.",
  "youtube_excerpt_prefix": "🍳 "
}
```

`tts_fallback`, `tts_max_attempts`, `loudness_lufs`, `true_peak_db`, `display_name`, `description`, `youtube_category_id`, `youtube_tags`, `youtube_hashtags`, `youtube_cta` y `youtube_excerpt_prefix` son opcionales. Una lista vacía `"tts_fallback": []` desactiva el fallback. Los campos `youtube_*` permiten que cada perfil tenga su propia marca y textos de publicación; si faltan, se aplican los valores neutros de `metadata.py`.

Perfiles incluidos:

- `profiles/generico.json`: **perfil por defecto**, voz neutra para cualquier temática; sin textos de YouTube propios (usa los neutros).
- `profiles/religioso.json`: ejemplo opcional para contenido de fe/oraciones, con voz más grave y textos de YouTube propios.
- `profiles/tech.json`: ejemplo mínimo con otra voz.

Para crear un perfil nuevo: copia `profiles/generico.json` a `profiles/<tematica>.json`, cambia el nombre y edita los campos; aparecerá en la lista de perfiles al reabrir la app. La app es un esqueleto reutilizable: no hay textos ni iconos religiosos en la interfaz por defecto.

### Constructor de proyectos (`project_builder.py`)

Es el motor que usa la GUI y puede usarse desde código:

- `split_text_into_scenes(text)`: párrafos → escenas; si no hay párrafos, agrupa frases de 2 en 2.
- `create_project(title=..., text=..., image_files=[...], music_file=..., aspect="16:9"|"9:16", ...)`: copia los assets a `assets/<perfil>/`, crea `input_scripts/<slug>.json` (con slug único) y devuelve `(ruta_guion, data)`.
- Después se llama a `main.build_video(ruta_guion, ...)`.

## 6. Pruebas

```powershell
# Unitarias (no escriben en output/ ni hacen peticiones reales a internet)
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Cubren validación (Fases 0–3), TTS (reintentos, fallback, caché, errores ElevenLabs y redacción de claves), subtítulos ASS (tiempos, zonas seguras, división de cues), parseo de `loudnorm`, metadata YouTube (incluida la neutralidad por defecto y los textos por perfil), constructor de proyectos, subida a YouTube con respuestas simuladas (credenciales, token/refresco, subida resumible, errores de cuota, registro del enlace), ayuda integrada y autotest de la GUI.

## 7. Estado y pendientes conocidos

- **Fases 0–4 y app de escritorio:** completadas y verificadas con renders reales (16:9 y 9:16, música, `--skip-tts`, fallback ElevenLabs→Edge, `.exe` empaquetado con FFmpeg incluido). La Fase 4 añade: sección **Ayuda** (F1), **Mis vídeos / vista previa** con reproducción y carpeta, **subida a YouTube** (OAuth de escritorio + API v3), app **neutra** con perfil `generico` por defecto e icono genérico.
- **Subida real a YouTube:** el código y los flujos están probados con respuestas simuladas; para subir de verdad hace falta crear el cliente OAuth de escritorio en Google Cloud (ver «Subir vídeos a YouTube»). Sin ese JSON la app muestra «falta configurar credenciales» y ofrece la Ayuda.
- **Assets de guiones antiguos:** faltan los 12 GIFs de `salmo23` (generador en `assets/religioso/images/generar_gifs_salmo23.py`), las 8 imágenes de `palabra_de_cristo` y las 4 de `jesuscalmalatormenta` (además este último no tiene `animation`). Esos guiones fallan la validación hasta completarlos; no afectan a la app, que crea sus propios guiones.
- **`split_batch.py` / `lote_claude.json`:** siguen en el esquema antiguo `visual_query`; el procesamiento por lotes actual es `main.py` sin argumentos (todos los guiones de `input_scripts/`).
- **ElevenLabs:** el fallback a Edge está verificado; la síntesis real con ElevenLabs depende de que la cuenta tenga créditos.
- **Renders de ejemplo:** `output/salmo91` y `output/videolargo` son renders antiguos y no se tocan.

## 8. Publicar una beta en GitHub

El `.zip` portable se distribuye como **asset de un GitHub Release** (el repo solo guarda código y assets ligeros):

```powershell
git add -A
git commit -m "Cambios de la app"
git push

# Sube el zip portable como release (beta):
gh release create v1.3-beta.1 "dist\VIDEOFACTORY_portable.zip" `
  --title "VIDEOFACTORY 1.3 beta 1" --notes-file RELEASE_NOTES.md
```

El `.gitignore` deja fuera `.env`, tokens y secretos de YouTube, medios pesados, `output/`, `cache/`, `build/` y `dist/`, así que el repositorio nunca contiene claves privadas ni la app de 500 MB.
