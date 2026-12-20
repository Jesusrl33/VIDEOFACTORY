from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from dotenv import load_dotenv

from metadata import build_youtube_metadata, write_youtube_metadata
from paths import ensure_ffmpeg_on_path, ensure_user_data
from tts_provider import synthesize_speech
from validation import (
    ValidationError,
    list_available_images,
    output_stem,
    resolve_image,
    resolve_target_resolution,
    validate_script_file,
)

BASE_DIR = ensure_user_data()
ensure_ffmpeg_on_path()
load_dotenv(BASE_DIR / ".env")

SINGLE_FRAME_ANIMATIONS = {"slow_zoom_in", "slow_zoom_out"}
ENCODER_AMF = "h264_amf"
ENCODER_X264 = "libx264"

SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
DEFAULT_PHRASE_GAP = 0.30
DEFAULT_SCENE_GAP = 0.55
DEFAULT_AUDIO_EQ = "bass=g=5:f=105:w=0.65,treble=g=-2.5:f=4400:w=0.8"
DEFAULT_LOUDNESS_LUFS = -16.0
DEFAULT_TRUE_PEAK_DB = -1.5
DEFAULT_LRA = 11.0
DEFAULT_MUSIC_VOLUME_DB = -14.0
DEFAULT_MUSIC_FADE_IN = 2.0
DEFAULT_MUSIC_FADE_OUT = 3.0
SUBTITLE_FONT = "Georgia"
# Opciones de subtítulos elegibles en la app
SUBTITLE_SIZE_SCALE = {"small": 0.85, "normal": 1.0, "large": 1.18}
SUBTITLE_COLORS = {"white": "&H00FFFFFF", "yellow": "&H0000FFFF"}
CACHE_DIR = BASE_DIR / "cache" / "tts"


# ---------------------------------------------------------------------------
# Cancelación y progreso (los usa la app de escritorio)
# ---------------------------------------------------------------------------

class RenderCancelled(Exception):
    """El usuario canceló la generación desde la app."""


_CANCEL_EVENT = None
_PROGRESS_CALLBACK = None


def set_cancel_event(event) -> None:
    """Registra el evento de cancelación activo (None para desactivarlo)."""
    global _CANCEL_EVENT
    _CANCEL_EVENT = event


def set_progress_callback(callback) -> None:
    """Registra callback(porcentaje, mensaje) para informar del progreso."""
    global _PROGRESS_CALLBACK
    _PROGRESS_CALLBACK = callback


def _cancelled() -> bool:
    return _CANCEL_EVENT is not None and _CANCEL_EVENT.is_set()


def _check_cancel() -> None:
    if _cancelled():
        raise RenderCancelled("Generación cancelada por el usuario")


def _report_progress(percent: float, message: str) -> None:
    if _PROGRESS_CALLBACK is None:
        return
    try:
        _PROGRESS_CALLBACK(max(0.0, min(100.0, float(percent))), message)
    except Exception:  # noqa: BLE001 - el progreso nunca debe romper el render
        pass


def _terminate_process(proc: subprocess.Popen) -> None:
    """Mata el proceso (y sus hijos) al cancelar."""
    try:
        if sys.platform.startswith("win"):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, check=False,
            )
        else:
            proc.terminate()
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# Tiempo y texto
# ---------------------------------------------------------------------------

def format_srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_ass_time(seconds: float) -> str:
    """Tiempo ASS: H:MM:SS.cc (centésimas de segundo)."""
    cs = int(round(max(0.0, seconds) * 100))
    hours, rem = divmod(cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, centis = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def get_audio_duration_seconds(audio_path: Path) -> float:
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True, text=True, check=True,
    )
    return float(probe.stdout.strip())


def split_into_phrases(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!…])\s+", text.strip())
    return [part.strip() for part in parts if part.strip()]


def wrap_subtitle_lines(text: str, max_chars: int = 30) -> str:
    return "\n".join(textwrap.wrap(" ".join(text.split()), width=max_chars))


# ---------------------------------------------------------------------------
# Subtítulos: layout por formato, cues y salida SRT + ASS
# ---------------------------------------------------------------------------

def build_subtitle_layout(
    width: int,
    height: int,
    *,
    size: str = "normal",
    color: str = "white",
) -> dict:
    """Estilo y zona segura de subtítulos en píxeles reales (PlayRes = resolución)."""
    is_vertical = height > width
    short_side = min(width, height)
    scale = SUBTITLE_SIZE_SCALE.get(str(size or "normal").strip().lower(), 1.0)
    font_size = max(20, int(round(short_side * 0.052 * scale)))
    margin_h = max(24, int(round(width * 0.07)))

    if is_vertical:
        # En Shorts la parte inferior queda tapada por la UI: subimos el texto.
        margin_v = int(round(height * 0.26))
        max_chars = 28
        max_lines = 3
        outline = 3.0
        shadow = 1.5
    else:
        margin_v = int(round(height * 0.065))
        max_chars = 46
        max_lines = 2
        outline = 3.0
        shadow = 1.5

    usable_width = max(1, width - 2 * margin_h)
    estimated_char_width = max(1.0, font_size * 0.56)
    fit_chars = max(10, int(usable_width / estimated_char_width))
    max_chars = min(max_chars, fit_chars)

    return {
        "width": width,
        "height": height,
        "is_vertical": is_vertical,
        "font_name": SUBTITLE_FONT,
        "font_size": font_size,
        "primary_colour": SUBTITLE_COLORS.get(
            str(color or "white").strip().lower(), SUBTITLE_COLORS["white"]
        ),
        "outline": outline,
        "shadow": shadow,
        "margin_h": margin_h,
        "margin_v": margin_v,
        "max_chars": max_chars,
        "max_lines": max_lines,
    }


def split_phrase_for_cues(text: str, max_chars: int, max_lines: int) -> list[str]:
    """Divide una frase en páginas de como máximo `max_lines` líneas de `max_chars`."""
    clean = " ".join((text or "").split())
    if not clean:
        return []
    lines = textwrap.wrap(
        clean,
        width=max(1, max_chars),
        break_long_words=True,
        break_on_hyphens=False,
    ) or [clean]
    max_lines = max(1, max_lines)
    return ["\n".join(lines[i:i + max_lines]) for i in range(0, len(lines), max_lines)]


def make_phrase_cues(phrase: str, start: float, end: float, layout: dict) -> list[dict]:
    """Convierte una frase en uno o varios cues contiguos proporcionales al texto."""
    pages = split_phrase_for_cues(phrase, layout["max_chars"], layout["max_lines"])
    if not pages:
        return []

    weights = [max(1, len(re.sub(r"\s+", "", page))) for page in pages]
    total_weight = sum(weights)
    duration = max(0.0, end - start)
    cues: list[dict] = []
    cursor = start
    accumulated = 0

    for idx, (page, weight) in enumerate(zip(pages, weights)):
        accumulated += weight
        is_last = idx == len(pages) - 1
        cue_end = end if is_last else start + duration * accumulated / total_weight
        cues.append({
            "start": round(cursor, 3),
            "end": round(cue_end, 3),
            "text": page,
        })
        cursor = cue_end
    return cues


def escape_ass_text(text: str) -> str:
    """Evita que llaves del texto se interpreten como etiquetas de estilo ASS."""
    safe = text.replace("{", "(").replace("}", ")")
    safe = safe.replace("\r", "").replace("\n", r"\N")
    return safe


def write_subtitles(out_dir: Path, cues: list[dict], layout: dict) -> tuple[Path, Path]:
    """Escribe subs.srt (compatible) y subs.ass (usado para quemar, con PlayRes real)."""
    srt_blocks: list[str] = []
    ass_events: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        start = float(cue["start"])
        end = float(cue["end"])
        text = str(cue["text"])
        srt_blocks.append(
            f"{idx}\n"
            f"{format_srt_time(start)} --> {format_srt_time(end)}\n"
            f"{text}\n"
        )
        ass_events.append(
            f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},Default,,0,0,0,,"
            f"{escape_ass_text(text)}"
        )

    srt_path = out_dir / "subs.srt"
    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")

    width = int(layout["width"])
    height = int(layout["height"])
    mh = int(layout["margin_h"])
    ass_text = (
        "[Script Info]\n"
        "; Generado por VIDEOFACTORY\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{layout['font_name']},{int(layout['font_size'])},"
        f"{layout.get('primary_colour', '&H00FFFFFF')},&H000000FF,&H90000000,&H90000000,"
        "0,0,0,0,100,100,0,0,1,"
        f"{float(layout['outline']):.1f},{float(layout['shadow']):.1f},2,"
        f"{mh},{mh},{int(layout['margin_v'])},1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(ass_events)
        + "\n"
    )
    ass_path = out_dir / "subs.ass"
    ass_path.write_text(ass_text, encoding="utf-8")
    return srt_path, ass_path


# ---------------------------------------------------------------------------
# Imágenes y filtros de movimiento
# ---------------------------------------------------------------------------

def _run_audio_ffmpeg(cmd: list[str], cwd: Path) -> None:
    _check_cancel()
    proc = subprocess.Popen(
        cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    while proc.poll() is None:
        if _cancelled():
            _terminate_process(proc)
            raise RenderCancelled("Generación cancelada por el usuario")
        time.sleep(0.1)
    _, stderr = proc.communicate()
    if proc.returncode != 0:
        tail = "\n".join((stderr or "").splitlines()[-20:])
        raise RuntimeError(
            f"FFmpeg falló al construir el audio (código {proc.returncode}):\n{tail}"
        )


def make_silence_wav(out_file: Path, duration_sec: float) -> None:
    _run_audio_ffmpeg(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi",
            "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo",
            "-t", f"{max(0.0, duration_sec):.4f}",
            "-c:a", "pcm_s16le",
            out_file.name,
        ],
        out_file.parent,
    )


def _decode_to_wav(src_mp3: Path, dst_wav: Path) -> float:
    _run_audio_ffmpeg(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", src_mp3.name,
            "-vn",
            "-ar", str(SAMPLE_RATE),
            "-ac", str(AUDIO_CHANNELS),
            "-c:a", "pcm_s16le",
            dst_wav.name,
        ],
        src_mp3.parent,
    )
    return get_audio_duration_seconds(dst_wav)


def get_available_images(profile_name: str) -> list[Path]:
    return list_available_images(BASE_DIR / "assets" / profile_name / "images")


def resolve_scene_images(
    scenes: list[dict],
    profile_name: str,
    allow_fallback: bool = False,
) -> list[dict]:
    img_dir = BASE_DIR / "assets" / profile_name / "images"
    pool = get_available_images(profile_name)
    missing: list[str] = []
    resolved: list[dict] = []

    for idx, scene in enumerate(scenes):
        requested = (scene.get("image_file") or "").strip()
        chosen = resolve_image(requested, img_dir, pool) if requested else None

        if chosen is None:
            if not allow_fallback:
                label = f"'{requested}'" if requested else "(sin image_file)"
                missing.append(f"escena {idx + 1}: {label}")
            elif pool:
                chosen = pool[idx % len(pool)]
                print(
                    f"  [aviso] escena {idx + 1}: imagen '{requested}' no encontrada; "
                    f"se usa fallback '{chosen.name}'"
                )
            else:
                missing.append(f"escena {idx + 1}: '{requested}' (pool de imágenes vacío)")

        resolved.append({**scene, "resolved_image": chosen})

    if missing:
        raise FileNotFoundError(
            f"Imágenes no encontradas en assets/{profile_name}/images/: "
            + "; ".join(missing)
            + ". Colócalas en esa carpeta o usa --allow-image-fallback para permitir sustituciones."
        )

    return resolved


def _zoompan_still_filter(
    input_idx: int,
    node: str,
    zoom_expr: str,
    dur: float,
    width: int,
    height: int,
    total_frames: int,
) -> str:
    """Zoom sobre UNA sola imagen de entrada (sin -loop); zoompan genera d=total_frames."""
    pad_w = int(round(width * 1.18))
    pad_h = int(round(height * 1.18))
    return (
        f"[{input_idx}:v]scale={pad_w}:{pad_h}:force_original_aspect_ratio=increase,"
        f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={total_frames}:s={width}x{height}:fps=30,"
        f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,setsar=1[{node}]"
    )


def build_still_image_filter(
    input_idx: int,
    node: str,
    anim: str,
    dur: float,
    scene_idx: int,
    width: int = 1080,
    height: int = 1920,
) -> str:
    """Genera un filtro suave de movimiento en la resolución indicada para imágenes estáticas."""
    safe_dur = max(dur, 1.0)
    progress = f"min(t/{safe_dur:.3f},1)"
    pad_w = int(round(width * 1.18))
    pad_h = int(round(height * 1.18))
    amp_x = max(int(round(width * 0.016)), 8)
    amp_y = max(int(round(height * 0.014)), 8)
    total_frames = max(int(round(safe_dur * 30)), 30)

    base = (
        f"[{input_idx}:v]scale={pad_w}:{pad_h}:force_original_aspect_ratio=increase,"
        f"fps=30,setsar=1,"
    )

    if anim == "slow_zoom_in":
        return _zoompan_still_filter(
            input_idx, node, f"1+0.10*min(on/{total_frames},1)",
            safe_dur, width, height, total_frames,
        )

    if anim == "slow_zoom_out":
        return _zoompan_still_filter(
            input_idx, node, f"1.10-0.10*min(on/{total_frames},1)",
            safe_dur, width, height, total_frames,
        )

    if anim == "subtle_breathing_zoom":
        dx = f"(iw-{width})/2 + {amp_x}*sin(t*0.8)"
        dy = f"(ih-{height})/2 + {amp_y}*cos(t*0.8)"
        return (
            f"{base}"
            f"crop={width}:{height}:x='{dx}':y='{dy}',"
            f"scale={width}:{height}:flags=bilinear[{node}]"
        )

    if anim == "slow_pan_right":
        return (
            f"{base}"
            f"crop={width}:{height}:x='(iw-{width})*{progress}':y='(ih-{height})/2'[{node}]"
        )

    if anim == "gentle_drift_up":
        return (
            f"{base}"
            f"crop={width}:{height}:x='(iw-{width})/2':y='(ih-{height})*(1-{progress})'[{node}]"
        )

    pan_expr = (
        f"(iw-{width})*(0.5+0.35*sin(t*0.22))"
        if scene_idx % 2 == 0
        else f"(iw-{width})*(0.5-0.35*sin(t*0.22))"
    )
    return (
        f"{base}"
        f"crop={width}:{height}:x='{pan_expr}':y='(ih-{height})/2'[{node}]"
    )


# ---------------------------------------------------------------------------
# Audio: TTS + pausas exactas + master (EQ, compresor, loudness, 48 kHz estéreo)
# ---------------------------------------------------------------------------

def _parse_loudnorm_stats(stderr: str) -> dict | None:
    """Extrae el JSON que imprime loudnorm en su primera pasada."""
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr or "", flags=re.DOTALL)
    if not matches:
        return None
    try:
        data = json.loads(matches[-1])
    except json.JSONDecodeError:
        return None
    required = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    if not all(key in data for key in required):
        return None
    for key in required:
        try:
            value = float(data[key])
        except (TypeError, ValueError):
            return None
        if not math.isfinite(value):
            return None
    return data


def _master_audio(
    out_dir: Path,
    raw_wav: Path,
    final_wav: Path,
    final_mp3: Path,
    profile: dict,
) -> dict:
    """Aplica EQ + compresor + loudnorm (2 pasadas si es posible) y exporta WAV 48k + MP3."""
    audio_eq = profile.get("audio_eq") or DEFAULT_AUDIO_EQ
    loudness_i = float(profile.get("loudness_lufs", DEFAULT_LOUDNESS_LUFS))
    true_peak = float(profile.get("true_peak_db", DEFAULT_TRUE_PEAK_DB))
    pre_chain = (
        f"{audio_eq},"
        "acompressor=threshold=-18dB:ratio=2.5:attack=15:release=150"
    )
    loudnorm_base = f"loudnorm=I={loudness_i:g}:TP={true_peak:g}:LRA={DEFAULT_LRA:g}"

    _check_cancel()
    first = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-nostats", "-y",
            "-i", raw_wav.name,
            "-af", f"{pre_chain},{loudnorm_base}:print_format=json",
            "-f", "null", "-",
        ],
        cwd=out_dir,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    stats = _parse_loudnorm_stats(first.stderr) if first.returncode == 0 else None

    if stats is not None:
        loudnorm_filter = (
            f"{loudnorm_base}"
            f":measured_I={stats['input_i']}"
            f":measured_LRA={stats['input_lra']}"
            f":measured_TP={stats['input_tp']}"
            f":measured_thresh={stats['input_thresh']}"
            f":offset={stats['target_offset']}"
            ":linear=true:print_format=summary"
        )
        two_pass = True
    else:
        loudnorm_filter = f"{loudnorm_base}:print_format=summary"
        two_pass = False

    _run_audio_ffmpeg(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", raw_wav.name,
            "-af", f"{pre_chain},{loudnorm_filter},aresample={SAMPLE_RATE}",
            "-ar", str(SAMPLE_RATE), "-ac", str(AUDIO_CHANNELS),
            "-c:a", "pcm_s16le",
            final_wav.name,
        ],
        out_dir,
    )
    _run_audio_ffmpeg(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", final_wav.name,
            "-c:a", "libmp3lame", "-b:a", "192k",
            "-ar", str(SAMPLE_RATE), "-ac", str(AUDIO_CHANNELS),
            final_mp3.name,
        ],
        out_dir,
    )
    return {
        "two_pass": two_pass,
        "measured_i": stats.get("input_i") if stats else None,
        "loudness_i": loudness_i,
        "true_peak": true_peak,
    }


async def build_audio_and_srt(
    scenes: list[dict],
    profile: dict,
    out_dir: Path,
    *,
    layout: dict,
    phrase_gap: float = DEFAULT_PHRASE_GAP,
    scene_gap: float = DEFAULT_SCENE_GAP,
    cache_dir: Path | None = None,
) -> tuple[list[dict], list[dict]]:
    """Sintetiza la voz, construye el audio maestro y devuelve (timings, cues)."""
    out_dir = Path(out_dir)
    temp_files: set[str] = set()

    def make_gap(filename: str, seconds: float) -> tuple[str | None, float]:
        if seconds <= 0:
            return None, 0.0
        gap_file = out_dir / filename
        make_silence_wav(gap_file, seconds)
        temp_files.add(gap_file.name)
        return gap_file.name, get_audio_duration_seconds(gap_file)

    phrase_gap_name, phrase_gap_dur = make_gap("silence_phrase.wav", float(phrase_gap))
    if abs(float(scene_gap) - float(phrase_gap)) < 1e-9:
        scene_gap_name, scene_gap_dur = phrase_gap_name, phrase_gap_dur
    else:
        scene_gap_name, scene_gap_dur = make_gap("silence_scene.wav", float(scene_gap))

    # --- plan de frases: una tarea por frase, sintetizadas en paralelo ---
    plan: list[dict] = []
    for s_idx, scene in enumerate(scenes):
        scene_phrases = split_into_phrases(scene.get("narration", ""))
        if not scene_phrases:
            raise ValueError(f"La escena {s_idx + 1} no tiene narración pronunciable")
        for p_idx, phrase in enumerate(scene_phrases):
            part_mp3 = out_dir / f"part_{s_idx:02d}_{p_idx:02d}.mp3"
            part_wav = out_dir / f"part_{s_idx:02d}_{p_idx:02d}.wav"
            temp_files.add(part_mp3.name)
            temp_files.add(part_wav.name)
            plan.append({
                "s": s_idx, "p": p_idx, "text": phrase, "mp3": part_mp3, "wav": part_wav,
            })
    items_by_key = {(item["s"], item["p"]): item for item in plan}
    planned_phrases = len(plan)
    print(f"  TTS: sintetizando {planned_phrases} frases...")
    _check_cancel()
    _report_progress(5, "Preparando la voz…")

    scene_timings: list[dict] = []
    cues: list[dict] = []
    concat_items: list[str] = []
    current_time = 0.0
    total_phrases = planned_phrases
    cached_count = 0
    fallback_counts: dict[tuple[str, str], int] = {}
    fallback_errors: dict[str, str] = {}
    disabled_providers: dict[str, str] = {}

    try:
        # Edge TTS es una llamada de red por frase: 3 en paralelo acelera bastante.
        semaphore = asyncio.Semaphore(3)
        results: dict[tuple[int, int], dict] = {}
        completed = 0

        async def _synthesize(item: dict) -> None:
            nonlocal completed
            _check_cancel()
            async with semaphore:
                _check_cancel()
                result = await synthesize_speech(
                    item["text"],
                    profile,
                    item["mp3"],
                    cache_dir=cache_dir,
                    disabled_providers=disabled_providers,
                )
            results[(item["s"], item["p"])] = result
            completed += 1
            if planned_phrases:
                _report_progress(
                    5 + 45 * completed / planned_phrases,
                    f"Voz: frase {completed} de {planned_phrases}",
                )

        tasks = [asyncio.create_task(_synthesize(item)) for item in plan]
        try:
            await asyncio.gather(*tasks)
        finally:
            # Al cancelar o fallar: cerrar las tareas pendientes antes de limpiar.
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

        for item in plan:
            result = results[(item["s"], item["p"])]
            if result.get("cached"):
                cached_count += 1
            if result.get("fallback_from"):
                primary = str(result["fallback_from"])
                key = (primary, str(result["provider"]))
                fallback_counts[key] = fallback_counts.get(key, 0) + 1
                fallback_errors.setdefault(primary, str(result.get("primary_error") or ""))
                # Si el primario ya falló, no repetir su llamada en cada frase.
                disabled_providers.setdefault(
                    primary,
                    str(result.get("primary_detail") or result.get("primary_error") or ""),
                )

        # Montaje en orden: duraciones, línea de tiempo y subtítulos.
        for s_idx, scene in enumerate(scenes):
            scene_phrases = split_into_phrases(scene.get("narration", ""))
            scene_start = current_time
            for p_idx, phrase in enumerate(scene_phrases):
                _check_cancel()
                item = items_by_key[(s_idx, p_idx)]
                dur = _decode_to_wav(item["mp3"], item["wav"])
                if dur <= 0:
                    raise RuntimeError(
                        f"La escena {s_idx + 1}, frase {p_idx + 1} produjo audio vacío o inválido"
                    )

                start_t = current_time
                end_t = current_time + dur
                current_time = end_t
                concat_items.append(item["wav"].name)
                cues.extend(make_phrase_cues(phrase, start_t, end_t, layout))

                if p_idx < len(scene_phrases) - 1 and phrase_gap_name:
                    concat_items.append(phrase_gap_name)
                    current_time += phrase_gap_dur

            # El silencio entre escenas pertenece a la escena actual: así la línea de
            # tiempo del vídeo cubre exactamente la misma duración que la voz y los subtítulos.
            if s_idx < len(scenes) - 1 and scene_gap_name:
                concat_items.append(scene_gap_name)
                current_time += scene_gap_dur

            scene_timings.append({
                "image_path": scene.get("resolved_image"),
                "animation": (scene.get("animation") or "").strip().lower(),
                "start": scene_start,
                "duration": current_time - scene_start,
            })

        if not concat_items:
            raise ValueError("No hay audio que ensamblar")

        _check_cancel()

        concat_list = out_dir / "concat_audio.txt"
        raw_wav = out_dir / "voice_raw.wav"
        temp_files.add(concat_list.name)
        temp_files.add(raw_wav.name)
        concat_list.write_text(
            "\n".join(f"file '{name}'" for name in concat_items),
            encoding="utf-8",
        )
        _run_audio_ffmpeg(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "concat", "-safe", "0",
                "-i", concat_list.name,
                "-c:a", "pcm_s16le",
                "-ar", str(SAMPLE_RATE), "-ac", str(AUDIO_CHANNELS),
                raw_wav.name,
            ],
            out_dir,
        )

        write_subtitles(out_dir, cues, layout)

        final_wav = out_dir / "voice_master.wav"
        final_mp3 = out_dir / "voice.mp3"
        stats = _master_audio(out_dir, raw_wav, final_wav, final_mp3, profile)
        _report_progress(56, "Audio maestro listo")
    finally:
        for name in temp_files:
            try:
                (out_dir / name).unlink(missing_ok=True)
                if name.endswith(".mp3"):
                    # Restos de una síntesis interrumpida (cancelación a mitad).
                    (out_dir / (Path(name).stem + ".part.mp3")).unlink(missing_ok=True)
            except OSError:
                # El archivo aún está abierto por una tarea cancelada; se ignora.
                pass

    for (primary, used), count in fallback_counts.items():
        error = fallback_errors.get(primary, "")
        if len(error) > 220:
            error = error[:217] + "..."
        print(
            f"  [aviso] TTS: '{primary}' falló ({error}); se usó '{used}' "
            f"en {count} de {total_phrases} frases"
        )

    voice_duration = get_audio_duration_seconds(final_wav)
    if abs(voice_duration - current_time) > 0.25:
        print(
            f"  [aviso] la voz master dura {voice_duration:.2f} s y la línea de tiempo "
            f"{current_time:.2f} s; revisa el audio"
        )

    loudness_note = "2 pasadas" if stats.get("two_pass") else "1 pasada"
    print(
        f"  Audio maestro listo: {total_phrases} frases ({cached_count} desde caché), "
        f"{len(cues)} cues, línea de tiempo {current_time:.2f} s, "
        f"voice_master.wav {voice_duration:.2f} s, loudness {loudness_note} "
        f"(objetivo {stats.get('loudness_i')} LUFS / {stats.get('true_peak')} dBTP)"
    )
    return scene_timings, cues


# ---------------------------------------------------------------------------
# Render de vídeo
# ---------------------------------------------------------------------------

def _ffmpeg_log_tail(log_path: Path, max_lines: int = 25) -> str:
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-max_lines:])


def _read_ffmpeg_progress(progress_path: Path) -> float | None:
    """Lee el último 'out_time' del archivo de progreso de FFmpeg (en segundos)."""
    try:
        text = progress_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    seconds: float | None = None
    for line in text.splitlines():
        if not line.startswith("out_time="):
            continue
        raw = line.split("=", 1)[1].strip()
        try:
            hours, minutes, secs = raw.split(":")
            seconds = int(hours) * 3600 + int(minutes) * 60 + float(secs)
        except ValueError:
            continue
    return seconds


def _run_ffmpeg_logged(
    cmd: list[str],
    cwd: Path,
    log_path: Path,
    *,
    duration: float | None = None,
    progress_path: Path | None = None,
) -> int:
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        log.write("CMD: " + " ".join(cmd) + "\n\n")
        log.flush()
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
        while proc.poll() is None:
            if _cancelled():
                _terminate_process(proc)
                raise RenderCancelled("Generación cancelada por el usuario")
            if duration and progress_path is not None:
                done = _read_ffmpeg_progress(progress_path)
                if done is not None:
                    frac = max(0.0, min(1.0, done / duration))
                    _report_progress(
                        58 + 39 * frac, f"Renderizando vídeo… {int(frac * 100)}%"
                    )
            time.sleep(0.4)
    return proc.returncode


def resolve_music_path(data: dict) -> Path | None:
    raw = data.get("music_file")
    if not isinstance(raw, str) or not raw.strip():
        return None
    path = Path(raw.strip()).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve()


def render_with_ffmpeg(
    out_dir: Path,
    video_name: str,
    scene_timings: list[dict],
    use_amf: bool,
    width: int = 1080,
    height: int = 1920,
    include_subtitles: bool = True,
    music_path: Path | None = None,
    music_volume_db: float = DEFAULT_MUSIC_VOLUME_DB,
    music_fade_in: float = DEFAULT_MUSIC_FADE_IN,
    music_fade_out: float = DEFAULT_MUSIC_FADE_OUT,
) -> str:
    """Renderiza el vídeo. Devuelve el encoder usado ('h264_amf' o 'libx264')."""
    if not scene_timings:
        raise ValueError("No hay escenas para renderizar")
    _check_cancel()
    _report_progress(58, "Renderizando vídeo… 0%")

    voice_file = out_dir / "voice_master.wav"
    if not voice_file.is_file():
        voice_file = out_dir / "voice.mp3"
    if not voice_file.is_file():
        raise FileNotFoundError(
            f"Falta voice_master.wav / voice.mp3 en {out_dir}; genera el audio primero"
        )

    if include_subtitles and not (out_dir / "subs.ass").is_file():
        raise FileNotFoundError(
            f"Falta {out_dir / 'subs.ass'} y los subtítulos están activados; "
            "genera el audio de nuevo o usa --skip-tts con un timeline.json actualizado"
        )

    missing = [
        f"escena {idx + 1}: {scene.get('image_path')}"
        for idx, scene in enumerate(scene_timings)
        if not scene.get("image_path") or not Path(scene["image_path"]).is_file()
    ]
    if missing:
        raise FileNotFoundError(
            "No se puede renderizar; faltan imágenes: " + "; ".join(missing)
        )

    if music_path is not None and not Path(music_path).is_file():
        raise FileNotFoundError(f"No se encontró la música de fondo: {music_path}")

    subs_filter = ",subtitles=subs.ass" if include_subtitles else ""

    inputs = ["-i", voice_file.name]
    next_input_idx = 1
    filter_parts: list[str] = []
    concat_inputs: list[str] = []

    for idx, scene in enumerate(scene_timings):
        img_path = Path(scene["image_path"]).resolve()
        dur = float(scene["duration"])
        anim = (scene.get("animation") or "").strip().lower()
        is_gif = img_path.suffix.lower() == ".gif"

        img_input_idx = next_input_idx
        if is_gif:
            inputs.extend(["-stream_loop", "-1", "-i", str(img_path)])
        elif anim in SINGLE_FRAME_ANIMATIONS:
            # zoompan debe recibir UN solo frame; con -loop 1 multiplicaría los frames por ~25x.
            inputs.extend(["-i", str(img_path)])
        else:
            inputs.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(img_path)])
        next_input_idx += 1

        node = f"v{idx}"
        if is_gif:
            filter_parts.append(
                f"[{img_input_idx}:v]trim=duration={dur:.3f},setpts=PTS-STARTPTS,"
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},fps=30,setsar=1[{node}]"
            )
        else:
            filter_parts.append(
                build_still_image_filter(
                    img_input_idx, node, anim, dur, idx, width=width, height=height
                )
            )
        concat_inputs.append(f"[{node}]")

    n = len(scene_timings)
    filter_parts.append(
        f"{''.join(concat_inputs)}concat=n={n}:v=1:a=0,"
        "eq=brightness=-0.10:contrast=1.05,"
        "scale=w=iw:h=ih:out_range=tv:out_color_matrix=bt709:flags=bicubic,"
        f"format=yuv420p{subs_filter}[vout]"
    )

    total_duration = sum(float(float(scene["duration"])) for scene in scene_timings)
    audio_map = "0:a"
    if music_path is not None:
        music_idx = next_input_idx
        inputs.extend(["-stream_loop", "-1", "-i", str(Path(music_path).resolve())])
        fade_in = max(0.0, min(float(music_fade_in), total_duration))
        fade_out = max(0.0, min(float(music_fade_out), total_duration))
        fade_out_start = max(0.0, total_duration - fade_out)
        filter_parts.append(
            f"[{music_idx}:a]atrim=duration={total_duration:.3f},asetpts=PTS-STARTPTS,"
            "loudnorm=I=-18:TP=-3:LRA=9,"
            f"aresample={SAMPLE_RATE},volume={float(music_volume_db):.2f}dB,"
            f"afade=t=in:st=0:d={fade_in:.3f},"
            f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}[music];"
            "[0:a][music]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
        )
        audio_map = "[aout]"

    filter_complex = ";".join(filter_parts)

    amf_args = [
        "-c:v", "h264_amf", "-quality", "balanced",
        "-b:v", "6M", "-maxrate", "8M", "-bufsize", "12M",
        "-pix_fmt", "yuv420p",
    ]
    x264_args = [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p",
    ]
    common_tail = [
        "-map", "[vout]", "-map", audio_map,
        "-c:a", "aac", "-b:a", "192k",
        "-ar", str(SAMPLE_RATE), "-ac", str(AUDIO_CHANNELS),
        "-movflags", "+faststart",
        "-shortest",
        video_name,
    ]
    base_cmd = [
        "ffmpeg", "-y", "-progress", "progress.txt",
        *inputs,
        "-filter_complex", filter_complex,
    ]

    log_path = out_dir / "render.log"
    progress_path = out_dir / "progress.txt"
    attempts: list[tuple[str, list[str]]] = []
    if use_amf:
        attempts.append((ENCODER_AMF, amf_args))
    attempts.append((ENCODER_X264, x264_args))

    last_failure: tuple[str, int] | None = None
    try:
        for encoder, codec_args in attempts:
            _check_cancel()
            code = _run_ffmpeg_logged(
                base_cmd + codec_args + common_tail, out_dir, log_path,
                duration=total_duration, progress_path=progress_path,
            )
            if code == 0:
                return encoder
            last_failure = (encoder, code)
            if encoder == ENCODER_AMF:
                print("  AMF falló; reintentando con libx264...")
    finally:
        progress_path.unlink(missing_ok=True)

    encoder, code = last_failure  # type: ignore[misc]
    raise RuntimeError(
        f"FFmpeg falló con {encoder} (código {code}). "
        f"Últimas líneas de {log_path}:\n{_ffmpeg_log_tail(log_path)}"
    )


def _save_timeline(
    timeline_path: Path,
    script_path: Path,
    slug: str,
    profile_name: str,
    width: int,
    height: int,
    out_dir: Path,
    scene_timings: list[dict],
    cues: list[dict],
    music_path: Path | None = None,
) -> None:
    voice_path = out_dir / "voice_master.wav"
    if not voice_path.is_file():
        voice_path = out_dir / "voice.mp3"
    timeline = {
        "script": script_path.name,
        "slug": slug,
        "profile": profile_name,
        "width": width,
        "height": height,
        "voice_file": voice_path.name,
        "voice_duration": get_audio_duration_seconds(voice_path),
        "total_scenes_duration": round(
            sum(float(item["duration"]) for item in scene_timings), 3
        ),
        "music_file": str(music_path) if music_path is not None else None,
        "scenes": [
            {
                "image_path": str(Path(item["image_path"]).resolve()),
                "animation": item["animation"],
                "start": round(float(item["start"]), 3),
                "duration": round(float(item["duration"]), 3),
            }
            for item in scene_timings
        ],
        "cues": [
            {
                "start": round(float(cue["start"]), 3),
                "end": round(float(cue["end"]), 3),
                "text": str(cue["text"]),
            }
            for cue in cues
        ],
    }
    timeline_path.write_text(
        json.dumps(timeline, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def apply_script_overrides(profile: dict, data: dict) -> dict:
    """Aplica al perfil los ajustes de voz opcionales del guion ('voice', 'rate', 'pitch').

    La app guarda en el guion la voz elegida para ese vídeo; el perfil no se modifica.
    """
    for key in ("voice", "rate", "pitch"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            profile[key] = value.strip()
    return profile


async def build_video(
    script_path: Path,
    *,
    out_root: Path | None = None,
    skip_tts: bool = False,
    no_subs: bool = False,
    no_amf: bool = False,
    allow_image_fallback: bool = False,
    no_music: bool = False,
    use_cache: bool = True,
) -> Path:
    script_path = Path(script_path)
    _check_cancel()
    data, errors, warnings = validate_script_file(
        script_path, BASE_DIR, allow_image_fallback=allow_image_fallback
    )
    for warning in warnings:
        print(f"  [aviso] {script_path.name}: {warning}")
    if errors:
        raise ValidationError(script_path.name, errors)
    assert data is not None
    _report_progress(3, "Preparando el proyecto…")

    profile_name = data["profile"].strip()
    profile_path = BASE_DIR / "profiles" / f"{profile_name}.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
    apply_script_overrides(profile, data)

    width, height = resolve_target_resolution(data)
    layout = build_subtitle_layout(
        width, height,
        size=str(data.get("subtitle_size") or "normal"),
        color=str(data.get("subtitle_color") or "white"),
    )
    include_subtitles = bool(data.get("subtitles", True)) and not no_subs
    slug = output_stem(script_path, data)

    phrase_gap = float(data.get("pause_between_phrases", DEFAULT_PHRASE_GAP))
    scene_gap = float(data.get("pause_between_scenes", DEFAULT_SCENE_GAP))
    music_path = None if no_music else resolve_music_path(data)
    music_volume_db = float(data.get("music_volume_db", DEFAULT_MUSIC_VOLUME_DB))
    music_fade_in = float(data.get("music_fade_in", DEFAULT_MUSIC_FADE_IN))
    music_fade_out = float(data.get("music_fade_out", DEFAULT_MUSIC_FADE_OUT))

    base_out = Path(out_root).expanduser().resolve() if out_root else BASE_DIR / "output"
    out_dir = base_out / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    video_path = out_dir / f"{slug}.mp4"
    timeline_path = out_dir / "timeline.json"

    scenes_with_images = resolve_scene_images(
        data["scenes"], profile_name, allow_fallback=allow_image_fallback
    )

    if skip_tts:
        if not timeline_path.is_file():
            raise FileNotFoundError(
                f"--skip-tts requiere {timeline_path.name} en {out_dir}; "
                "ejecuta antes sin --skip-tts"
            )
        voice_ok = (out_dir / "voice_master.wav").is_file() or (out_dir / "voice.mp3").is_file()
        if not voice_ok:
            raise FileNotFoundError(
                f"--skip-tts requiere voice_master.wav o voice.mp3 en {out_dir}; "
                "ejecuta antes sin --skip-tts"
            )
        saved = json.loads(timeline_path.read_text(encoding="utf-8-sig"))
        scene_timings = saved.get("scenes") or []
        if len(scene_timings) != len(scenes_with_images):
            raise ValueError(
                f"timeline.json tiene {len(scene_timings)} escenas y el guion "
                f"{len(scenes_with_images)}; vuelve a generar el audio"
            )
        saved_cues = saved.get("cues")
        if not isinstance(saved_cues, list) or not saved_cues:
            raise ValueError(
                "timeline.json no contiene 'cues' (formato antiguo); "
                "vuelve a generar el audio sin --skip-tts"
            )
        # Permite cambiar animación/imagen/estilo sin volver a sintetizar voz.
        for idx, item in enumerate(scene_timings):
            scene = scenes_with_images[idx]
            item["animation"] = (scene.get("animation") or "").strip().lower()
            item["image_path"] = str(Path(scene["resolved_image"]).resolve())
        write_subtitles(out_dir, saved_cues, layout)
        print(f"  Reutilizando audio y timeline existentes en {out_dir}")
    else:
        cache_dir = CACHE_DIR if use_cache else None
        scene_timings, cues = await build_audio_and_srt(
            scenes_with_images,
            profile,
            out_dir,
            layout=layout,
            phrase_gap=phrase_gap,
            scene_gap=scene_gap,
            cache_dir=cache_dir,
        )
        _save_timeline(
            timeline_path, script_path, slug, profile_name,
            width, height, out_dir, scene_timings, cues, music_path=music_path,
        )

    try:
        encoder = render_with_ffmpeg(
            out_dir,
            video_path.name,
            scene_timings,
            use_amf=not no_amf,
            width=width,
            height=height,
            include_subtitles=include_subtitles,
            music_path=music_path,
            music_volume_db=music_volume_db,
            music_fade_in=music_fade_in,
            music_fade_out=music_fade_out,
        )
    except RenderCancelled:
        video_path.unlink(missing_ok=True)
        raise
    label = "AMF / RX 6600 XT" if encoder == ENCODER_AMF else "libx264"
    print(f"Vídeo listo ({label}) en: {video_path}")
    _report_progress(97, "Guardando metadata…")

    duration = get_audio_duration_seconds(video_path)
    meta = build_youtube_metadata(
        data,
        slug=slug,
        width=width,
        height=height,
        duration=duration,
        profile_name=profile_name,
        profile=profile,
    )
    write_youtube_metadata(out_dir, meta)
    print(
        f"  Metadata YouTube lista ({meta['kind']}, {len(meta['tags'])} etiquetas): "
        f"{out_dir / 'youtube.txt'}"
    )
    _report_progress(100, "Vídeo listo")
    return video_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _resolve_script_target(arg: str, scripts_dir: Path) -> Path:
    raw = Path(arg)
    if raw.is_file():
        return raw.resolve()
    base_candidate = BASE_DIR / arg
    if base_candidate.is_file():
        return base_candidate.resolve()
    in_scripts = scripts_dir / arg
    if in_scripts.is_file():
        return in_scripts.resolve()
    if not in_scripts.suffix:
        candidate = in_scripts.with_suffix(".json")
        if candidate.is_file():
            return candidate.resolve()

    query = Path(arg).stem.lower()
    matches = sorted(
        p for p in scripts_dir.glob("*.json")
        if p.stem.lower().startswith(query)
    )
    if len(matches) == 1:
        return matches[0].resolve()
    if len(matches) > 1:
        raise ValueError(
            f"Hay varios guiones que empiezan por '{arg}': {[m.name for m in matches]}"
        )
    raise FileNotFoundError(
        f"No se encontró ningún guion que coincida con '{arg}' en {scripts_dir}"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Genera vídeos con voz, imágenes y subtítulos a partir de input_scripts/*.json"
    )
    parser.add_argument(
        "script", nargs="?",
        help="Nombre, prefijo o ruta de un guion (por defecto: todos los de input_scripts/)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Solo valida perfiles/guiones y muestra la salida prevista; no sintetiza ni renderiza",
    )
    parser.add_argument(
        "--skip-tts", action="store_true",
        help="Reutiliza la voz, timeline.json y cues existentes; útil para probar filtros",
    )
    parser.add_argument(
        "--no-subs", action="store_true",
        help="No quemar subtítulos (el SRT/ASS se sigue generando)",
    )
    parser.add_argument(
        "--no-amf", action="store_true",
        help="Usar libx264 directamente (sin intentar h264_amf)",
    )
    parser.add_argument(
        "--no-music", action="store_true",
        help="Ignorar la música de fondo configurada en el guion",
    )
    parser.add_argument(
        "--no-cache", action="store_true",
        help="No leer ni escribir la caché de frases TTS (cache/tts/)",
    )
    parser.add_argument(
        "--allow-image-fallback", action="store_true",
        help="Permitir sustituir imágenes ausentes por el pool (comportamiento antiguo)",
    )
    parser.add_argument(
        "--out-dir", type=Path, default=None,
        help="Carpeta raíz de salida (por defecto: output/ del repositorio)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    scripts_dir = BASE_DIR / "input_scripts"

    try:
        if args.script:
            scripts = [_resolve_script_target(args.script, scripts_dir)]
        else:
            scripts = sorted(scripts_dir.glob("*.json"))
    except (ValueError, FileNotFoundError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    if not scripts:
        print(f"[error] No hay guiones en {scripts_dir}", file=sys.stderr)
        return 1

    out_root = Path(args.out_dir).expanduser().resolve() if args.out_dir else None
    failures: list[tuple[str, str]] = []
    seen_slugs: dict[str, str] = {}

    for script_path in scripts:
        try:
            data, errors, warnings = validate_script_file(
                script_path, BASE_DIR, allow_image_fallback=args.allow_image_fallback
            )
            if args.dry_run:
                for warning in warnings:
                    print(f"[aviso] {script_path.name}: {warning}")
            if errors:
                raise ValidationError(script_path.name, errors)
            assert data is not None

            slug = output_stem(script_path, data)
            if slug in seen_slugs:
                raise ValidationError(
                    script_path.name,
                    [f"slug de salida duplicado '{slug}' (ya usado por {seen_slugs[slug]})"],
                )
            seen_slugs[slug] = script_path.name

            if args.dry_run:
                width, height = resolve_target_resolution(data)
                profile_name = data["profile"].strip()
                profile = json.loads(
                    (BASE_DIR / "profiles" / f"{profile_name}.json").read_text(encoding="utf-8-sig")
                )
                provider = (profile.get("tts_provider") or "edge").strip().lower()
                print(
                    f"[dry-run] {script_path.name}: OK -> {slug} "
                    f"({width}x{height}), {len(data['scenes'])} escenas, "
                    f"TTS {provider}, música {'sí' if data.get('music_file') else 'no'}"
                )
                continue

            print(f"Procesando {script_path.name} -> {slug} ({len(data['scenes'])} escenas)...")
            asyncio.run(
                build_video(
                    script_path,
                    out_root=out_root,
                    skip_tts=args.skip_tts,
                    no_subs=args.no_subs,
                    no_amf=args.no_amf,
                    allow_image_fallback=args.allow_image_fallback,
                    no_music=args.no_music,
                    use_cache=not args.no_cache,
                )
            )
        except Exception as exc:  # noqa: BLE001 - se informa y se continúa con el resto
            detail = "; ".join(exc.errors) if isinstance(exc, ValidationError) else str(exc)
            failures.append((script_path.name, detail))
            print(f"[error] {script_path.name}: {detail}", file=sys.stderr)

    if failures:
        print(f"\n{len(failures)} guion(es) con error:", file=sys.stderr)
        for name, message in failures:
            print(f"  - {name}: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
