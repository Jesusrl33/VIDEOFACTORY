"""Contenido de la Ayuda integrada y del LEEME de la app empaquetada."""
from __future__ import annotations

HELP_TITLE = "Ayuda de VIDEOFACTORY"

HELP_SECTIONS: list[tuple[str, str]] = [
    ("Uso rápido", """1. Escribe un título para el vídeo (se usa también en la metadata de YouTube).
2. Escribe la narración. Deja una línea en blanco entre escenas; si escribes todo seguido, la app agrupa las frases de 2 en 2.
3. Añade las imágenes o GIF con «Añadir imágenes o GIF…». Puedes reordenarlas con «Subir» y «Bajar».
4. Elige el formato: «Vídeo horizontal 16:9» (1920×1080) o «Short vertical 9:16» (1080×1920).
5. Opcional: activa «Música de fondo», ajusta su volumen y las pausas.
6. Pulsa «Generar vídeo». Cuando termine se abrirá la vista previa con botones para reproducir, abrir la carpeta o subir a YouTube.
- Mientras se genera, la barra muestra el progreso real (voz, audio maestro, render) y el botón «Cancelar» detiene el proceso sin dejar un vídeo a medias.
- «Añadir a cola» guarda el proyecto actual para generarlo después del que esté en marcha (la cola se procesa en orden).
- La app guarda un borrador automático: si cierras, al reabrir recuperas título, texto, imágenes y opciones. «Nuevo» (en el encabezado) empieza de cero.
- En cada apartado de la app hay un botón «Limpiar»: en Datos restablece título, formato y perfil; en Narración vacía el texto (Ctrl+Z dentro del recuadro permite recuperar el texto escrito); en Imágenes quita todas; en Opciones restablece música, volumen, AMF y pausas; en YOUTUBE (OPCIONAL) desmarca «Subir a YouTube al terminar»; en Registro vacía el registro."""),

    ("Narración y escenas", """- Cada escena se convierte en una o varias frases de voz. La voz se sintetiza frase a frase y se unen con pequeñas pausas naturales.
- En la sección «Narración» puedes elegir la voz con el selector «Voz» (o mantener la del perfil) y pulsar «Probar voz» para escuchar una muestra de la voz elegida (necesita internet).
- Los deslizadores «Velocidad» y «Tono» ajustan el ritmo y el tono de esa voz; se guardan en el guion de este vídeo (el perfil no cambia).
- Las frases se sintetizan en paralelo (varias a la vez) para que los vídeos largos tarden menos.
- Si separas el texto en párrafos (línea en blanco), cada párrafo es una escena.
- Si escribes un solo bloque, las frases se agrupan de 2 en 2 (o hasta unos 260 caracteres por escena).
- Debajo del recuadro se muestra el número de escenas, palabras y una duración estimada orientativa.
- Si hay más escenas que imágenes, las imágenes se repiten en bucle en el mismo orden.
- Para un buen resultado, escribe frases completas y con puntuación normal. Evita símbolos raros o texto sin letras."""),

    ("Imágenes y GIF", """- Formatos admitidos: JPG, PNG, WEBP y GIF animado.
- Las imágenes fijas reciben un movimiento suave de acercamiento, alejamiento, desplazamiento o respiración (se asigna en ciclo automáticamente).
- Los GIF se reproducen en bucle durante la escena (la animación elegida se ignora en GIF).
- Cualquier imagen o GIF que elijas se copia a assets/<perfil>/images/ para que el proyecto no dependa del archivo original.
- Puedes reordenar la lista arrastrando las filas (o con «Subir»/«Bajar»).
- Las imágenes se recortan para llenar el formato 16:9 o 9:16 sin deformarse; coloca lo importante en el centro."""),

    ("Formatos y calidad", """- Vídeo horizontal 16:9: 1920×1080, pensado para YouTube normal.
- Short vertical 9:16: 1080×1920. Los subtítulos se colocan por encima de la zona de botones y descripción de Shorts. Para que YouTube lo trate como Short debe durar como máximo 3 minutos; la app añade #Shorts al título automáticamente.
- Salida siempre en MP4 H.264 (yuv420p, rango TV), audio AAC estéreo 48 kHz a 192 kbps y faststart.
- Se intenta acelerar con AMD AMF (gráficas AMD); si no está disponible, se usa libx264 automáticamente.
- Los subtítulos se generan en SRT y ASS; el vídeo quema el ASS con fuente Georgia (contorno y sombra para que se lean siempre). Puedes desactivar «Quemar subtítulos» si prefieres añadirlos después en YouTube.
- En «Datos del vídeo → Subtítulos» puedes elegir el tamaño (Normal, Pequeño, Grande) y el color (Blanco, Amarillo) del texto quemado."""),

    ("Diseño y temas", """- La app tiene cuatro temas visuales: «píxel» (claro, con fondo cálido y bordes oscuros), «CRT» (oscuro, con pantalla azul profunda y texto amarillo de fósforo), «cristal» (azul hielo con tarjetas redondeadas) y «aero» (azul brillante estilo Windows Vista/2008, con fondo de cristal, tarjetas redondeadas y brillos).
- En el encabezado hay un botón («Modo claro», «Modo oscuro», «Modo cristal» o «Modo Aero») que cambia de tema al instante, en ciclo, y recuerda la preferencia entre sesiones.
- El tema se aplica también a la ventana de Ayuda y a la de Vista previa.
- El resto del contenido (título, narración, imágenes, opciones) no cambia.
- El tema aero usa la fuente D3 Globalism (incluida en assets/fonts) para el título grande y Bahnschrift para los encabezados; el fondo se genera con assets/theme/generar_fondos.py.
- El tamaño y la posición de la ventana se recuerdan entre sesiones.
- Cada apartado tiene un botón «Limpiar»."""),

    ("Perfiles y voces", """- Un perfil es un archivo en profiles/<nombre>.json con la voz, velocidad, tono, ecualización, ajustes de audio y textos de YouTube.
- La app incluye «Voz neutra (español)», el perfil por defecto y válido para cualquier temática (cocina, historia, tutoriales, motivación…), y «Religioso / oraciones (español)» para contenido de fe, además de otros perfiles que añadas.
- La voz por defecto (Edge TTS) es gratuita y necesita conexión a internet. La primera vez que se genera un vídeo se descargan las frases; después se guardan en cache/tts/ para acelerar repeticiones.
- En la sección «Narración» puedes elegir otra voz de la lista (español, de México, de España, de Colombia o Latino neutro). Esa elección se guarda en el guion solo para ese vídeo; el perfil sigue siendo el valor por defecto. Además puedes fijar voz, velocidad y tono directamente en el JSON del guion (campos opcionales "voice", "rate" y "pitch").
- Si usas ElevenLabs u OpenAI, añade tus claves en el archivo .env (mira .env.example). Las claves nunca se muestran en la interfaz ni en los registros.
- El audio final se normaliza a −16 LUFS con pico máximo de −1,5 dBTP (ajustable en el perfil con loudness_lufs y true_peak_db).
- Para crear otro perfil: copia profiles/generico.json, cámbiale el nombre de archivo y edita display_name, voice, rate, pitch, voice_instructions, youtube_tags, youtube_hashtags, youtube_cta, youtube_excerpt_prefix y youtube_category_id. Aparecerá en la lista de perfiles al reiniciar la app."""),

    ("Música, pausas y subtítulos", """- Música de fondo: MP3, WAV, M4A, AAC, OGG o FLAC. Si dura menos que el vídeo, se repite en bucle.
- Volumen de la música: de −30 dB a 0 dB (por defecto −14 dB). El valor negativo más bajo se oye más suave; −12 a −18 dB suele quedar bien bajo la voz.
- La música se normaliza antes de mezclarla y lleva fundido de entrada (2 s) y salida (3 s) para no cortar en seco.
- Pausa entre frases (por defecto 0,30 s) y pausa entre escenas (por defecto 0,55 s). Ambas admiten de 0 a 5 segundos.
- «Aceleración AMD (AMF)» usa la gráfica si puede; si falla, cambia solo a libx264 sin estropear el vídeo."""),

    ("Subir a YouTube", """La app puede subir el vídeo directamente a tu canal usando la API oficial de YouTube. Solo hay que preparar el acceso una vez:

PREPARACIÓN (una sola vez, en el navegador con la cuenta del canal):
1. Entra en https://console.cloud.google.com/ con la cuenta Google dueña del canal y crea un proyecto.
2. Ve a «APIs y servicios» → «Biblioteca», busca «YouTube Data API v3» y pulsa «Habilitar».
3. En «APIs y servicios» → «Pantalla de consentimiento de OAuth» (o «Google Auth Platform»):
   - Tipo de usuario: «Externo».
   - Rellena el nombre de la app y tu correo.
   - En «Usuarios de prueba» añade el correo de tu cuenta de YouTube.
   - Si la app queda en modo «Prueba», la conexión puede caducar a los 7 días; si caduca, vuelve a pulsar «Conectar cuenta».
4. En «APIs y servicios» → «Credenciales» → «Crear credenciales» → «ID de cliente de OAuth»:
   - Tipo: «Aplicación de escritorio» (Desktop app).
   - Ponle un nombre y pulsa «Crear».
   - Pulsa «Descargar JSON» (archivo client_secret_….json).
5. En VIDEOFACTORY, sección 5 · YOUTUBE (OPCIONAL) → «Conectar cuenta…».
   - Selecciona el JSON descargado (se copia como youtube_client_secret.json en la carpeta de la app).
   - Se abrirá el navegador: inicia sesión, acepta los permisos y vuelve a la app.
   - El estado debe cambiar a «Conectada».

USO:
- Marca «Subir a YouTube al terminar» antes de generar, elige la privacidad («Privado», «No listado» o «Público») y pulsa «Generar vídeo».
- También puedes subir cualquier vídeo ya generado desde la ventana de Vista previa con «Subir a YouTube».
- El progreso sale en el Registro. Al terminar, el enlace se guarda en youtube.json y youtube.txt y se muestra en la Vista previa.

COSAS IMPORTANTES DE YOUTUBE:
- Cada proyecto de Google Cloud tiene una cuota diaria (orientativa, unos 6 vídeos al día con la cuota gratuita).
- Los proyectos de API sin auditoría pueden subir «Público» y quedar igualmente en Privado por política de YouTube. Si pasa, publica el vídeo desde YouTube Studio o solicita la auditoría en tu proyecto.
- Si YouTube indica que la cuenta no tiene canal, crea primero un canal en YouTube y vuelve a conectar.
- Los archivos youtube_client_secret.json, .youtube_token.json y .env son privados: no los compartas ni los subas a internet.
- Para desconectar la cuenta: botón «Desconectar» en Opciones → YouTube. También puedes revocar el acceso desde tu cuenta de Google."""),

    ("Carpeta de vídeos y vista previa", """- Todos los vídeos se guardan en la carpeta «output» que está junto a la app (o en la raíz del repo en desarrollo): output/<slug>/.
- Archivos de cada vídeo: <slug>.mp4 (vídeo final), youtube.txt y youtube.json (título, descripción, etiquetas y enlace si se subió), subs.ass y subs.srt (subtítulos), voice_master.wav y voice.mp3 (voz maestra), timeline.json (tiempos) y render.log.
- Botones «Carpeta de vídeos» (siempre disponible) y «Abrir carpeta» abren el Explorador; si ya hay un vídeo, queda seleccionado.
- «Vista previa» abre una ventana con la lista de vídeos generados, una miniatura, los datos del vídeo y la metadata. Desde ahí puedes:
  · Reproducir el vídeo con el reproductor del sistema.
  · Copiar la metadata para pegarla en YouTube Studio.
  · Abrir la carpeta o subir el vídeo a YouTube.
- El historial se lee de la carpeta output: aunque cierres y vuelvas a abrir la app, tus vídeos siguen ahí."""),

    ("Problemas frecuentes", """- «No se encontró ffmpeg/ffprobe»: en la app empaquetada no debería pasar (van incluidos en ffmpeg/bin). En desarrollo instálalos o copia ffmpeg.exe y ffprobe.exe en ffmpeg/bin junto al proyecto.
- Error de voz / sin audio: Edge TTS necesita internet. Comprueba la conexión al servidor de voz. Si usas ElevenLabs sin créditos, la app lo avisa y usa Edge automáticamente.
- «Falta subs.ass…» al usar --skip-tts: el timeline es antiguo; genera una vez sin --skip-tts.
- El vídeo no se crea: mira la última línea del Registro; el detalle completo está en render.log dentro de la carpeta del vídeo.
- Windows SmartScreen al abrir el .exe: aparece porque el ejecutable no tiene firma de pago. Pulsa «Más información» → «Ejecutar de todas formas».
- No se puede escribir en la carpeta: mueve la app a Escritorio o Documentos, no la dejes en Archivos de programa ni la ejecutes dentro del .zip.
- YouTube: «La autorización ya no es válida» → vuelve a pulsar «Conectar cuenta». «Límite diario» → prueba mañana. «API no habilitada» → activa YouTube Data API v3 en tu proyecto.
- La app no responde mientras genera: es normal, el vídeo se procesa en segundo plano; el progreso aparece en el Registro y la barra superior. No cierres la ventana hasta que termine.
- Error al arrancar en la app empaquetada: revisa error_inicio.txt que se crea junto al .exe."""),

    ("Privacidad y datos", """- Todo el proceso ocurre en tu PC. La app solo usa internet para: la voz en la nube (Edge TTS o el proveedor que elijas) y la subida a YouTube si la activas.
- Tus claves de ElevenLabs/OpenAI viven en .env; el acceso a YouTube en .youtube_token.json y youtube_client_secret.json. No se muestran en la interfaz ni se envían a terceros.
- Los guiones, imágenes, música, caché y vídeos se guardan localmente en las carpetas de la app."""),

    ("Adaptarla a otra temática (esqueleto)", """VIDEOFACTORY es neutra de serie: no hay textos ni iconos religiosos en la interfaz. Está pensada como esqueleto reutilizable:
- Perfil: crea profiles/<tematica>.json partiendo de profiles/generico.json. Ahí defines la voz (voice, rate, pitch), las instrucciones del modelo, el ecualizador y los textos de YouTube (youtube_tags, youtube_hashtags, youtube_cta, youtube_excerpt_prefix, youtube_category_id).
- Si no defines textos de YouTube, se usan los valores neutros de metadata.py: #video #contenido, etiquetas genéricas y «Suscríbete al canal para ver más vídeos».
- Cada guion guarda su perfil y su metadata; puedes tener perfiles de cocina, historia, idiomas, etc. en la misma instalación.
- La app no impone tema: tú pones el título, el texto, las imágenes y la música.
- Tema visual: la app ofrece dos temas (píxel claro y CRT oscuro); elige con el botón del encabezado y elige entre las dos.
"""),
]

HELP_INTRO = (
    "VIDEOFACTORY crea vídeos listos para YouTube (horizontales 16:9 y Shorts 9:16) "
    "a partir de un texto, tus imágenes o GIF y, si quieres, música de fondo. "
    "Genera la voz, los subtítulos, el MP4 final y la metadata para publicar. "
    "Pulsa F1 en cualquier momento para volver a abrir esta ayuda."
)


def help_plain_text() -> str:
    parts = [HELP_TITLE, "=" * len(HELP_TITLE), "", HELP_INTRO, ""]
    for heading, body in HELP_SECTIONS:
        parts.extend([heading, "-" * len(heading), body.strip(), ""])
    return "\n".join(parts).rstrip() + "\n"
