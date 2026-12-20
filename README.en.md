# VIDEOFACTORY

> Spanish version: [README.md](README.md)

Desktop app + Python/FFmpeg pipeline to create videos with voice, images and subtitles. It is a **neutral, reusable skeleton** for any topic (cooking, history, tutorials, motivation, faith…):

- **Long 16:9 videos** (1920×1080) for YouTube.
- **9:16 Shorts** (1080×1920).
- Neural TTS voice (free Edge TTS by default; ElevenLabs/OpenAI optional), still images or animated GIFs, burned-in subtitles, optional background music, normalized master audio (−16 LUFS) and YouTube-ready metadata.
- **Built-in help** (“Ayuda” button or F1 key), **preview** of the generated videos with playback and metadata, and **optional YouTube upload** from the app itself.
- Default voice profile **“Neutral voice (Spanish)”**; the `religioso` profile remains as an optional example for faith content.
- **New design**: four visual themes — “pixel” (light), “CRT” (dark), “crystal” (ice blue) and “aero” (glossy 2008 blue with a glass background and rounded cards) — chosen with the header button (“Modo claro / Modo oscuro / Modo cristal / Modo Aero”, cycling; the choice is remembered between sessions).
- **“Limpiar” (Clear) button in every section**: Data, Narration, Images and GIFs, Options and Log.
- **Per-video voice**: the Narration section has a “Voz” selector (Spanish Edge TTS voices) and a “Probar voz” button; the choice is stored in the script for that video only. Optional `voice`, `rate` and `pitch` fields in the script JSON can also override the profile's voice/speed/pitch.

> Note: the app UI is in Spanish. This English README is for developers and testers.

## 1. Desktop app (the easy way)

**With the portable `.exe` (recommended for end users):**

1. Use the `dist/VIDEOFACTORY/` folder (or the `dist/VIDEOFACTORY_portable.zip` file).
2. Unzip it into a folder you can write to (Desktop, Documents…).
3. Double-click **`VIDEOFACTORY.exe`**. No need to install Python, VS Code or FFmpeg: everything is bundled.

**From the repository (development):**

```powershell
.\iniciar_app.bat            # opens the app without a console (pythonw)
.\iniciar_app_debug.bat      # opens the app with the console (for debugging)
```

Using the window:

1. Write a **title** and the **narration**. Separate scenes with a blank line; if you write a single block, sentences are grouped 2 by 2.
2. Choose **Horizontal 16:9 video** or **9:16 vertical Short**, the voice profile (default `generico`: “Neutral voice”), the voice, speed/pitch, and whether you want burned-in subtitles (with their size and colour).
3. Add **images or GIFs** (used in order; if there are more scenes than images they loop). You can reorder them by dragging the rows.
4. Optionally enable **Background music**, adjust its volume (dB) and change the pauses between sentences/scenes.
5. Optionally, in **5 · YOUTUBE (OPTIONAL)**, press **“Conectar cuenta…”**, choose the privacy and tick **“Subir a YouTube al terminar”**.
6. Press **“Generar vídeo”**. When it finishes, the **My videos / Preview** window opens with the video selected.

While rendering you will see the **real progress** (voice, master audio and render) and can press **“Cancelar”** to stop without leaving a half-written video. **“Añadir a cola”** queues the current project to render afterwards. The app **autosaves a draft** and restores it on reopen; **“Nuevo”** starts from scratch.

Every section has a **“Limpiar”** button: in **Data** it resets title, format and profile; in **Narration** it clears the text (Ctrl+Z inside the box restores it); in **Images and GIFs** it removes them all; in **Options** it resets music, volume, AMF and pauses; in **YOUTUBE (OPTIONAL)** it unticks the upload-at-finish box; in **Log** it clears the log.

The **Narration** section also has a **“Voz”** selector (Spanish Edge TTS voices) and a **“Probar voz”** button to hear a sample of the chosen voice. The choice is stored in the script for that video only.

Always-available buttons:

- **Ayuda · F1** (or F1 anywhere): built-in guide (usage, formats, profiles, YouTube, troubleshooting, how to adapt the app to another topic).
- **Mis vídeos / Vista previa**: list of every video in `output/` with thumbnail, duration, metadata (`youtube.txt`) and buttons for **Play**, **Open folder**, **Copy metadata**, **Upload to YouTube** and **Open on YouTube**.
- **Carpeta de vídeos**: opens Explorer at `output/` (with the last video selected if it exists).

The app copies the chosen files to `assets/<profile>/`, saves the script to `input_scripts/<slug>.json`, renders into `output/<slug>/` and writes YouTube metadata. Everything it creates stays next to `VIDEOFACTORY.exe` (in development, in the repo root). Do not run it from inside the `.zip` and do not put it in `Program Files` (it needs write access next to itself).

### Uploading videos to YouTube (optional)

The app uses the **official YouTube Data API v3** with desktop OAuth2 (local loopback + browser). It is configured once:

1. In [Google Cloud Console](https://console.cloud.google.com/) create a project and enable **YouTube Data API v3**.
2. In **OAuth consent screen** choose **External**, set a name and your email, and add your YouTube account under **Test users** (in “Testing” mode the authorization may expire after 7 days; just press “Conectar cuenta…” again).
3. In **Credentials** → **Create credentials** → **OAuth client ID** choose **Desktop app** and download the JSON.
4. In the app: **5 · YOUTUBE (OPTIONAL) → “Conectar cuenta…”** → pick that JSON (saved as `youtube_client_secret.json` next to the `.exe`) → the browser opens → sign in and accept. The status becomes **“conectada”**.
5. Tick **“Subir a YouTube al terminar”** before generating, or upload any existing video from **Mis vídeos → Subir a YouTube**.

Details:

- The token is stored only in `.youtube_token.json` (local, git-ignored). Keys and tokens are never shown in the UI or logs. “Desconectar” deletes the local token.
- Uploads are **resumable** (4 MiB chunks with retries and token refresh), with progress in the Log and status bar. When done, the link is saved to `youtube.json` and `youtube.txt` (`ENLACE YOUTUBE`).
- Privacy: **Private** (default), **Unlisted** or **Public**. Unaudited API projects may leave a “Public” upload private; if that happens, publish it from YouTube Studio.
- Quota: 10,000 units/day per project; each upload uses ~1,600, i.e. about 6 videos/day.
- Alternative without credentials: `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET` in `.env`.
- CLI: `python youtube_uploader.py --status | --connect | --disconnect`, `python youtube_uploader.py --client-secret <path.json>`, and `python youtube_uploader.py output\<slug> --privacy private|unlisted|public`.

### Rebuilding the `.exe`

Requirements: FFmpeg/ffprobe on `PATH` (they are copied into the package) and the dev dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe build_exe.py            # creates dist\VIDEOFACTORY\
.\.venv\Scripts\python.exe build_exe.py --skip-build --zip   # also creates the .zip
```

Result: `dist/VIDEOFACTORY/VIDEOFACTORY.exe` + `_internal/` + `ffmpeg/bin/{ffmpeg,ffprobe}.exe` + `LEEME.txt`.

Diagnostics for the packaged executable (no window):

```powershell
.\dist\VIDEOFACTORY\VIDEOFACTORY.exe --self-test                  # writes self_test.txt
.\dist\VIDEOFACTORY\VIDEOFACTORY.exe --run-script input_scripts\salmo91.json   # writes cli_run.log
```

## 2. Command line (CLI)

```powershell
# Validate every script without synthesizing or rendering
.\.venv\Scripts\python.exe main.py --dry-run

# Process one script (name, prefix or path)
.\.venv\Scripts\python.exe main.py videolargo

# Process every script in input_scripts/ (invalid ones are reported and skipped)
.\.venv\Scripts\python.exe main.py

# Reuse voice_master.wav/voice.mp3, timeline.json and cues; regenerate ASS/SRT and render
.\.venv\Scripts\python.exe main.py videolargo --skip-tts

# Options: no AMF, no burned subtitles, no music, no TTS cache, another output folder
.\.venv\Scripts\python.exe main.py videolargo --no-amf --no-subs --no-music --no-cache --out-dir C:\temp\pruebas

# Replace missing images with the pool (old behaviour; now an error by default)
.\.venv\Scripts\python.exe main.py videolargo --allow-image-fallback
```

YouTube upload from the CLI (`youtube_uploader.py`):

```powershell
.\.venv\Scripts\python.exe youtube_uploader.py --status          # credentials and account connected?
.\.venv\Scripts\python.exe youtube_uploader.py --connect         # opens the browser (OAuth)
.\.venv\Scripts\python.exe youtube_uploader.py output\mi_video   # uploads the MP4 in that folder
.\.venv\Scripts\python.exe youtube_uploader.py output\mi_video --privacy unlisted
.\.venv\Scripts\python.exe youtube_uploader.py --disconnect      # deletes the local token
```

`--skip-tts` requires a `timeline.json` with `cues` (generated by this version); if the timeline is old, regenerate without `--skip-tts`.

## 3. Development requirements

- Windows with Python 3.14 (`.venv` included in the project).
- FFmpeg/ffprobe on `PATH` (tested with FFmpeg 9.1 full build: `libx264`, `h264_amf`, `libass`, `zoompan`, `libmp3lame`, `aac`). If `ffmpeg/bin/ffmpeg.exe` exists next to the app or in the repo, it is used automatically.
- `Georgia` font installed on Windows (used by the ASS subtitles).
- Dependencies pinned in `requirements.txt` / `requirements-dev.txt`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### Configuration and keys

- Copy `.env.example` to `.env` and fill in only the keys you use (in the packaged app, `.env` lives next to the `.exe`).
- `python-dotenv` **does not overwrite** variables already defined in Windows. If you have an old user-level variable (e.g. `ELEVENLABS_API_KEY`), update or delete it there; a new `.env` will not replace it.
- Profiles live in `profiles/<name>.json` and scripts in `input_scripts/*.json`. The default is `generico` (neutral Edge TTS voice, no keys). `religioso` is an optional example profile with its own YouTube texts.
- For YouTube: `youtube_client_secret.json` (Google OAuth client JSON) and `.youtube_token.json` stay next to the `.exe` (or in the repo root in development). Both are git-ignored; do not share them.

## 4. Audio, subtitle and video flow

1. **Validation** (`validation.py`): profile, script, format, animations, images, music, pauses and metadata fields. Accepts UTF-8 with BOM. Errors are shown together with context.
2. **Robust TTS** (`tts_provider.py`):
   - Provider chain: the profile's `tts_provider` and, on failure, `tts_fallback` (defaults to `["edge"]` if the primary is not Edge; `[]` disables the fallback).
   - Interpreted errors (e.g. ElevenLabs `quota_exceeded` → “no credits or quota exhausted”), keys redacted in logs.
   - Retries only on 429/5xx/network (`tts_max_attempts`, default 3); non-retriable errors (401/quota) go straight to the fallback.
   - If the primary fails in a video it is disabled for the following sentences; the cache is checked first.
   - Sentence cache in `cache/tts/` (key = provider + text + parameters); `--no-cache` disables it.
3. **Master audio** (`main.py`):
   - Voice sentence by sentence → 48 kHz stereo WAV; configurable pauses between sentences (0.30 s) and scenes (0.55 s).
   - Profile EQ + compressor + **2-pass** `loudnorm` to the target (`loudness_lufs` −16 LUFS, `true_peak_db` −1.5 dBTP).
   - Outputs: `voice_master.wav` (used by the render) and `voice.mp3` 192 kbps for compatibility.
4. **Subtitles** (`main.py`):
   - `subs.srt` and `subs.ass` are generated. The render burns **only `subs.ass`**.
   - `PlayResX/PlayResY` = real resolution, Georgia font, outline 3, shadow 1.5, `WrapStyle: 2`.
   - Safe areas per format: in 9:16 the subtitles stay above the Shorts buttons/description area; in 16:9 they are centred at the bottom. Long sentences are split into several `cues` proportional to their duration (max 2 lines in 16:9, 3 in 9:16).
5. **Render** (`render_with_ffmpeg`):
   - One input per scene (still image with `zoompan`/`scale`/`crop`, looping GIF), `concat`, soft darkening, `yuv420p` TV range.
   - Optional music: loops, trimmed to the voice duration, normalized to −18 LUFS, `music_volume_db` and fade in/out applied, mixed with `amix` without renormalizing.
   - `h264_amf` with a capped bitrate (6/8/12 Mbps depending on resolution) and automatic fallback to `libx264` (`veryfast`, CRF 23) if it fails.
   - Final audio AAC 192 kbps, 48 kHz, stereo. `-movflags +faststart`. Full command in `render.log`.
6. **YouTube metadata** (`metadata.py`): writes `youtube.json` and `youtube.txt` with title (≤100 chars; adds `#Shorts` for vertical), description with a narration excerpt and call to action, hashtags, tags (≤500 chars, deduplicated and accent-insensitive), `made_for_kids`, language and category. Texts come from the profile (`youtube_tags`, `youtube_hashtags`, `youtube_cta`, `youtube_excerpt_prefix`, `youtube_category_id`) or the script (`description`, `tags`, `hashtags`); if undefined, neutral values are used (`#video`, `#contenido`, “Suscríbete al canal para ver más vídeos.”, category 22).
7. **YouTube upload** (`youtube_uploader.py`): optional and decoupled from the render. Desktop OAuth2 with PKCE and browser, local token with automatic refresh, resumable upload with retries and the link recorded in `youtube.json` / `youtube.txt`.

### Output

Folder `output/<slug>/`:

| File | Contents |
|---|---|
| `<slug>.mp4` | Final video with voice, music and subtitles |
| `voice_master.wav` / `voice.mp3` | Normalized 48 kHz stereo master voice |
| `subs.ass` / `subs.srt` | Subtitles (ASS is the one burned) |
| `timeline.json` | Scenes, `cues`, voice duration, music used; reused by `--skip-tts` |
| `youtube.json` / `youtube.txt` | Metadata for YouTube Studio (plus the link if uploaded) |
| `render.log` | FFmpeg command, attempts and render output |

## 5. Script schema

Every new field is optional; the minimum is `profile`, `scenes` (with `narration`, `image_file` and `animation`) and the format.

```json
{
  "slug": "receta_pasta_rapida",
  "title": "Receta de pasta rápida y fácil",
  "profile": "generico",
  "mode": "long",
  "aspect_ratio": "16:9",
  "resolution": "1920x1080",
  "subtitles": true,
  "description": "Optional text for the YouTube description.",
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
      "narration": "Scene text.",
      "image_file": "receta_pasta_01.jpg",
      "animation": "slow_zoom_in"
    }
  ]
}
```

- `aspect_ratio`: `"16:9"` or `"9:16"`. `resolution` must be coherent and use even dimensions. `mode` (`"long"`/`"short"`) is optional and must match the orientation.
- `slug`: if missing, the file name is used; the output directory uses the sanitized slug.
- `subtitles` must be a boolean (`true`/`false`).
- `profile` must exist in `profiles/`.
- `animation`: `subtle_breathing_zoom`, `slow_zoom_in`, `slow_zoom_out`, `slow_pan_right`, `gentle_drift_up`. For GIFs it is ignored and the GIF loop is played.
- Images in `assets/<profile>/images/` (exact or case-insensitive match). If one is missing it fails with a clear error unless `--allow-image-fallback`.
- `music_file`: absolute path or relative to the project data root. `music_volume_db` ∈ [−40, 0] (default −14), fades ∈ [0, 15] s (2 and 3 by default).
- Pauses ∈ [0, 5] s (0.30 and 0.55 by default).
- `description`, `tags`, `hashtags`, `made_for_kids`, `language`: feed the YouTube metadata.

### Profile (`profiles/<name>.json`)

```json
{
  "display_name": "Voz neutra (español)",
  "description": "Neutral profile for any topic.",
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

`tts_fallback`, `tts_max_attempts`, `loudness_lufs`, `true_peak_db`, `display_name`, `description`, `youtube_category_id`, `youtube_tags`, `youtube_hashtags`, `youtube_cta` and `youtube_excerpt_prefix` are optional. An empty list `"tts_fallback": []` disables the fallback. The `youtube_*` fields let each profile have its own branding and publishing texts; if missing, the neutral values from `metadata.py` apply.

Included profiles:

- `profiles/generico.json`: **default profile**, neutral voice for any topic; no YouTube texts of its own (uses the neutral ones).
- `profiles/religioso.json`: optional example for faith/prayer content, with a deeper voice and its own YouTube texts.
- `profiles/tech.json`: minimal example with another voice.

To create a new profile: copy `profiles/generico.json` to `profiles/<topic>.json`, rename it and edit the fields; it will appear in the profile list when you reopen the app. The app is a reusable skeleton: there are no religious texts or icons in the interface by default.

### Project builder (`project_builder.py`)

It is the engine the GUI uses and can be used from code:

- `split_text_into_scenes(text)`: paragraphs → scenes; without paragraphs, groups sentences 2 by 2.
- `create_project(title=..., text=..., image_files=[...], music_file=..., aspect="16:9"|"9:16", ...)`: copies assets to `assets/<profile>/`, creates `input_scripts/<slug>.json` (unique slug) and returns `(script_path, data)`.
- Then `main.build_video(script_path, ...)` is called.

## 6. Tests

```powershell
# Unit tests (they do not write to output/ or make real internet requests)
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

They cover validation (Phases 0–3), TTS (retries, fallback, cache, ElevenLabs errors and key redaction), ASS subtitles (timings, safe areas, cue splitting), `loudnorm` parsing, YouTube metadata (including default neutrality and per-profile texts), the project builder, YouTube upload with simulated responses (credentials, token/refresh, resumable upload, quota errors, link recording), built-in help and the GUI self-test.

## 7. Status and known pending work

- **Phases 0–4 and the desktop app:** complete and verified with real renders (16:9 and 9:16, music, `--skip-tts`, ElevenLabs→Edge fallback, packaged `.exe` with FFmpeg included). Phase 4 adds: **Help** section (F1), **My videos / preview** with playback and folder, **YouTube upload** (desktop OAuth + v3 API), **neutral** app with the `generico` profile by default and a generic icon.
- **Real YouTube upload:** code and flows are tested with simulated responses; uploading for real requires creating the desktop OAuth client in Google Cloud (see “Uploading videos to YouTube”). Without that JSON the app shows “falta configurar credenciales” and offers Help.
- **Legacy script assets:** the 12 GIFs of `salmo23` are missing (generator in `assets/religioso/images/generar_gifs_salmo23.py`), as are the 8 images of `palabra_de_cristo` and the 4 of `jesuscalmalatormenta` (the latter also lacks `animation`). Those scripts fail validation until completed; they do not affect the app, which creates its own scripts.
- **`split_batch.py` / `lote_claude.json`:** still on the old `visual_query` schema; current batch processing is `main.py` with no arguments (every script in `input_scripts/`).
- **ElevenLabs:** the Edge fallback is verified; real ElevenLabs synthesis depends on the account having credits.
- **Example renders:** `output/salmo91` and `output/videolargo` are old renders and are left untouched.

## 8. Publishing a beta on GitHub

The portable `.zip` is distributed as a **GitHub Release** asset (the repo only stores code and light assets):

```powershell
git add -A
git commit -m "Cambios de la app"
git push

# Sube el zip portable como release (beta):
gh release create v1.3-beta.1 "dist\VIDEOFACTORY_portable.zip" `
  --title "VIDEOFACTORY 1.3 beta 1" --notes-file RELEASE_NOTES.md
```

`.gitignore` keeps out `.env`, YouTube tokens/client secrets, heavy media, `output/`, `cache/`, `build/` and `dist/`, so the repository never contains private keys or the 500 MB app.
