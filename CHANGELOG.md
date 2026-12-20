# Registro de cambios / Changelog

## v1.3-beta.1 (2026-12-20)

### Español
- Cuatro temas visuales: **píxel** (claro), **CRT** (oscuro), **cristal** (azul hielo) y **aero** (2008, con fondo de cristal, tarjetas redondeadas y botones brillantes). Botón de tema en el encabezado y preferencia recordada entre sesiones.
- Botón **«Limpiar»** en cada apartado (datos, narración, imágenes, opciones, YouTube y registro).
- Generación con **progreso real por fases** y botón **«Cancelar»**: detiene FFmpeg, limpia temporales y no deja un MP4 a medias.
- **Autoguardado del borrador** y **«Nuevo proyecto»**; se recuerda el tamaño y la posición de la ventana.
- **Voz por vídeo**: selector de voces Edge en español, «Probar voz» y deslizadores de **velocidad/tono** guardados en el guion de ese vídeo.
- **Síntesis TTS en paralelo** (3 frases a la vez) y caché segura para frases repetidas.
- **Tamaño y color de los subtítulos** quemados (Normal/Pequeño/Grande; Blanco/Amarillo).
- **Reordenar imágenes arrastrando** filas y **cola de trabajos** («Añadir a cola»).
- Perfil «Voz neutra» mejorado (es-MX-JorgeNeural, −4 %, −2 Hz, EQ corregido) y fuente **D3 Globalism** en el tema aero.
- Código: `gui_theme.py` (temas/fuentes/botones), `version.py`; 112 tests unitarios + E2E de render, cancelación, borrador y YouTube simulado.

### English
- Four visual themes: **pixel** (light), **CRT** (dark), **crystal** (ice blue) and **aero** (2008, glass wallpaper, rounded cards and glossy buttons). Theme button in the header and preference remembered between sessions.
- **"Limpiar"** (clear) button in every section (data, narration, images, options, YouTube and log).
- Generation with **real phase progress** and a **"Cancelar"** button: kills FFmpeg, cleans temp files and leaves no half-written MP4.
- **Draft autosave** and **"Nuevo proyecto"**; window size and position are remembered.
- **Per-video voice**: Spanish Edge voice selector, "Probar voz" and **speed/pitch** sliders stored in that video's script.
- **Parallel TTS synthesis** (3 sentences at once) and safe caching for repeated sentences.
- **Burned subtitle size and colour** (Normal/Small/Large; White/Yellow).
- **Reorder images by dragging** rows and a **job queue** ("Añadir a cola").
- Improved "Neutral voice" profile (es-MX-JorgeNeural, −4 %, −2 Hz, fixed EQ) and **D3 Globalism** font in the aero theme.
- Code: `gui_theme.py` (themes/fonts/buttons), `version.py`; 112 unit tests + render, cancel, draft and simulated YouTube E2E.
