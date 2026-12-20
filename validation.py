"""Validación y utilidades de configuración de VIDEOFACTORY."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SUPPORTED_PROVIDERS = ("edge", "elevenlabs", "openai")
SUPPORTED_ANIMATIONS = (
    "subtle_breathing_zoom",
    "slow_zoom_in",
    "slow_zoom_out",
    "slow_pan_right",
    "gentle_drift_up",
)
ASPECT_RESOLUTIONS = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
DEFAULT_RESOLUTION = (1080, 1920)
IMAGE_EXTENSIONS = {".gif", ".jpg", ".jpeg", ".png", ".webp"}

_RESOLUTION_RE = re.compile(r"^\s*(\d+)\s*[xX]\s*(\d+)\s*$")
_SLUG_RE = re.compile(r"[^A-Za-z0-9_-]+")
_RATE_RE = re.compile(r"^[+-]?\d{1,3}%$")
_PITCH_RE = re.compile(r"^[+-]?\d{1,3}Hz$")
_PRONOUNCEABLE_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]")


class ValidationError(ValueError):
    """Errores de validación acumulados de un perfil o guion."""

    def __init__(self, source: str | Path, errors: list[str]):
        self.source = str(source)
        self.errors = list(errors)
        super().__init__(f"{self.source}: " + "; ".join(self.errors))


def parse_resolution(value: Any) -> tuple[int, int] | None:
    """Convierte '1920x1080' (o '1920X1080') en (1920, 1080)."""
    if not isinstance(value, str):
        return None
    match = _RESOLUTION_RE.match(value)
    if not match:
        return None
    width, height = int(match.group(1)), int(match.group(2))
    if width <= 0 or height <= 0:
        return None
    return width, height


def resolve_target_resolution(data: dict) -> tuple[int, int]:
    """Resolución explícita si es válida; si no, la estándar del aspect_ratio; si no, 1080x1920."""
    parsed = parse_resolution(data.get("resolution"))
    if parsed is not None:
        return parsed
    aspect = data.get("aspect_ratio")
    if isinstance(aspect, str) and aspect.strip() in ASPECT_RESOLUTIONS:
        return ASPECT_RESOLUTIONS[aspect.strip()]
    return DEFAULT_RESOLUTION


def sanitize_slug(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _SLUG_RE.sub("_", value.strip()).strip("_-")


def output_stem(script_path: Path, data: dict) -> str:
    """Identificador de salida: slug saneado si existe; si no, el nombre del archivo."""
    return sanitize_slug(data.get("slug")) or script_path.stem


def list_available_images(images_dir: Path) -> list[Path]:
    if not images_dir.is_dir():
        return []
    files = [
        p
        for p in images_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    return sorted(files, key=lambda p: p.name.lower())


def resolve_image(requested: str, images_dir: Path, pool: list[Path]) -> Path | None:
    """Busca una imagen por nombre exacto y, si no, sin distinguir mayúsculas/minúsculas."""
    requested = (requested or "").strip()
    if not requested:
        return None
    direct = images_dir / requested
    if direct.is_file():
        return direct
    by_name = {p.name.lower(): p for p in pool}
    return by_name.get(requested.lower())


def validate_profile(profile_name: str, profile: Any) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(profile, dict):
        return [f"perfil '{profile_name}': el JSON raíz debe ser un objeto"], []

    provider = profile.get("tts_provider")
    if provider is None:
        warnings.append(f"perfil '{profile_name}': sin 'tts_provider'; se usará 'edge'")
    elif not isinstance(provider, str) or not provider.strip():
        errors.append(f"perfil '{profile_name}': 'tts_provider' debe ser texto no vacío")
    elif provider.strip().lower() not in SUPPORTED_PROVIDERS:
        errors.append(
            f"perfil '{profile_name}': proveedor no soportado '{provider}' "
            f"(usa: {', '.join(SUPPORTED_PROVIDERS)})"
        )

    if "tts_fallback" in profile:
        fallback_raw = profile.get("tts_fallback")
        if fallback_raw is None:
            fallback_items: list[Any] = []
        elif isinstance(fallback_raw, str):
            fallback_items = [fallback_raw]
        elif isinstance(fallback_raw, list):
            fallback_items = fallback_raw
        else:
            fallback_items = []
            errors.append(
                f"perfil '{profile_name}': 'tts_fallback' debe ser texto o lista de proveedores"
            )
        for item in fallback_items:
            if not isinstance(item, str) or item.strip().lower() not in SUPPORTED_PROVIDERS:
                errors.append(
                    f"perfil '{profile_name}': 'tts_fallback' contiene un proveedor no soportado "
                    f"{item!r} (usa: {', '.join(SUPPORTED_PROVIDERS)})"
                )

    if "tts_max_attempts" in profile:
        attempts = profile.get("tts_max_attempts")
        if isinstance(attempts, bool) or not isinstance(attempts, int) or not (1 <= attempts <= 5):
            errors.append(
                f"perfil '{profile_name}': 'tts_max_attempts' debe ser un entero entre 1 y 5"
            )

    if "youtube_tags" in profile:
        value = profile.get("youtube_tags")
        if not isinstance(value, list) or any(
            not isinstance(item, str) or not item.strip() for item in value
        ):
            errors.append(
                f"perfil '{profile_name}': 'youtube_tags' debe ser una lista de textos no vacíos"
            )

    if "youtube_hashtags" in profile:
        value = profile.get("youtube_hashtags")
        items = [value] if isinstance(value, str) else value
        if not isinstance(items, list) or any(
            not isinstance(item, str) or not item.strip() for item in items
        ):
            errors.append(
                f"perfil '{profile_name}': 'youtube_hashtags' debe ser texto o una lista de textos"
            )

    for key in ("display_name", "description", "youtube_cta"):
        if key in profile:
            value = profile.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"perfil '{profile_name}': '{key}' debe ser texto no vacío")

    if "youtube_excerpt_prefix" in profile and not isinstance(profile.get("youtube_excerpt_prefix"), str):
        errors.append(f"perfil '{profile_name}': 'youtube_excerpt_prefix' debe ser texto")

    if "youtube_category_id" in profile:
        value = profile.get("youtube_category_id")
        if not isinstance(value, str) or not value.strip().isdigit() or len(value.strip()) > 4:
            errors.append(
                f"perfil '{profile_name}': 'youtube_category_id' debe ser un número de categoría de YouTube (ej. '22')"
            )

    if "loudness_lufs" in profile:
        value = profile.get("loudness_lufs")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (-30 <= value <= -8):
            errors.append(
                f"perfil '{profile_name}': 'loudness_lufs' debe ser un número entre -30 y -8"
            )

    if "true_peak_db" in profile:
        value = profile.get("true_peak_db")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (-9 <= value <= 0):
            errors.append(
                f"perfil '{profile_name}': 'true_peak_db' debe ser un número entre -9 y 0"
            )

    if "audio_eq" in profile:
        if not isinstance(profile["audio_eq"], str) or not profile["audio_eq"].strip():
            errors.append(f"perfil '{profile_name}': 'audio_eq' debe ser texto no vacío")
    else:
        warnings.append(f"perfil '{profile_name}': sin 'audio_eq'; se usará el ecualizador por defecto")

    for key in ("rate", "pitch"):
        if key in profile and not isinstance(profile[key], str):
            errors.append(f"perfil '{profile_name}': '{key}' debe ser texto (ej. '-4%', '-6Hz')")

    return errors, warnings


def validate_script_data(
    data: Any,
    script_path: Path,
    root: Path,
    allow_image_fallback: bool = False,
) -> tuple[list[str], list[str]]:
    """Valida el contenido de un guion ya cargado. Devuelve (errores, avisos)."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, dict):
        return ["el JSON raíz debe ser un objeto"], []

    # --- perfil ---
    profile_name = data.get("profile")
    images_dir: Path | None = None
    if not isinstance(profile_name, str) or not profile_name.strip():
        errors.append("falta 'profile' (texto)")
    else:
        profile_name = profile_name.strip()
        profile_path = root / "profiles" / f"{profile_name}.json"
        if not profile_path.is_file():
            errors.append(f"perfil no encontrado: profiles/{profile_name}.json")
        else:
            try:
                profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
            except Exception as exc:  # noqa: BLE001 - se reporta como error de validación
                errors.append(f"no se pudo leer profiles/{profile_name}.json: {exc}")
            else:
                profile_errors, profile_warnings = validate_profile(profile_name, profile)
                errors.extend(profile_errors)
                warnings.extend(profile_warnings)
        images_dir = root / "assets" / profile_name / "images"

    # --- subtítulos ---
    if "subtitles" in data and not isinstance(data["subtitles"], bool):
        errors.append("'subtitles' debe ser booleano true/false")
    if "subtitle_size" in data:
        size = data.get("subtitle_size")
        if not isinstance(size, str) or size.strip().lower() not in ("small", "normal", "large"):
            errors.append("'subtitle_size' debe ser 'small', 'normal' o 'large'")
    if "subtitle_color" in data:
        color = data.get("subtitle_color")
        if not isinstance(color, str) or color.strip().lower() not in ("white", "yellow"):
            errors.append("'subtitle_color' debe ser 'white' o 'yellow'")

    # --- slug / título ---
    if "slug" in data and sanitize_slug(data.get("slug")) == "":
        errors.append("'slug' está vacío o no contiene caracteres válidos")
    elif not data.get("slug"):
        warnings.append("sin 'slug'; la salida usará el nombre del archivo")
    if "title" in data and not isinstance(data.get("title"), str):
        errors.append("'title' debe ser texto")
    if not data.get("title"):
        warnings.append("sin 'title' (útil para la metadata de YouTube)")

    # --- metadata YouTube (todos opcionales) ---
    if "description" in data and not isinstance(data.get("description"), str):
        errors.append("'description' debe ser texto")
    for key in ("tags", "hashtags"):
        if key in data:
            value = data.get(key)
            invalid_list = isinstance(value, list) and any(not isinstance(item, str) for item in value)
            if not isinstance(value, (list, str)) or invalid_list:
                errors.append(f"'{key}' debe ser texto o una lista de textos")
    if "made_for_kids" in data and not isinstance(data.get("made_for_kids"), bool):
        errors.append("'made_for_kids' debe ser booleano true/false")
    if "language" in data:
        language = data.get("language")
        if not isinstance(language, str) or not language.strip() or len(language.strip()) > 10:
            errors.append("'language' debe ser un código de idioma corto (ej. 'es')")

    # --- voz por vídeo (opcional; sobrescribe la del perfil solo en este guion) ---
    if "voice" in data:
        voice = data.get("voice")
        if not isinstance(voice, str) or not voice.strip() or len(voice.strip()) > 120:
            errors.append("'voice' debe ser un id de voz no vacío (ej. 'es-MX-JorgeNeural')")
    if "rate" in data:
        rate = data.get("rate")
        if not isinstance(rate, str) or not _RATE_RE.match(rate.strip()):
            errors.append("'rate' debe ser texto con formato de velocidad (ej. '-4%', '+10%')")
    if "pitch" in data:
        pitch = data.get("pitch")
        if not isinstance(pitch, str) or not _PITCH_RE.match(pitch.strip()):
            errors.append("'pitch' debe ser texto con formato de tono (ej. '-2Hz', '+5Hz')")

    # --- pausas naturales (opcionales) ---
    for key in ("pause_between_phrases", "pause_between_scenes"):
        if key in data:
            value = data.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not (0 <= value <= 5):
                errors.append(f"'{key}' debe ser un número entre 0 y 5 (segundos)")

    # --- música de fondo opcional ---
    music_raw = data.get("music_file")
    if music_raw is not None:
        if not isinstance(music_raw, str) or not music_raw.strip():
            errors.append("'music_file' debe ser una ruta de archivo de audio no vacía")
        else:
            music_path = Path(music_raw.strip()).expanduser()
            if not music_path.is_absolute():
                music_path = root / music_path
            if not music_path.is_file():
                errors.append(f"'music_file' no encontrado: {music_raw}")

    for key, low, high in (
        ("music_volume_db", -40, 0),
        ("music_fade_in", 0, 15),
        ("music_fade_out", 0, 15),
    ):
        if key in data:
            value = data.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not (low <= value <= high):
                errors.append(f"'{key}' debe ser un número entre {low} y {high}")

    # --- resolución / aspecto ---
    aspect = data.get("aspect_ratio")
    res_raw = data.get("resolution")
    parsed_res: tuple[int, int] | None = None

    if res_raw is not None:
        parsed_res = parse_resolution(res_raw)
        if parsed_res is None:
            errors.append(f"'resolution' inválida: {res_raw!r} (formato esperado: ANCHOxALTO, ej. 1920x1080)")
        else:
            width, height = parsed_res
            if width % 2 or height % 2:
                errors.append(f"'resolution' {res_raw} tiene dimensiones impares; H.264 yuv420p requiere pares")

    if aspect is not None:
        if not isinstance(aspect, str) or aspect.strip() not in ASPECT_RESOLUTIONS:
            errors.append(f"'aspect_ratio' inválido: {aspect!r} (usa '16:9' o '9:16')")
        elif parsed_res is not None:
            aspect_clean = aspect.strip()
            expected_w, expected_h = ASPECT_RESOLUTIONS[aspect_clean]
            width, height = parsed_res
            is_landscape = width > height
            if is_landscape != (aspect_clean == "16:9"):
                errors.append(f"'resolution' {res_raw} contradice 'aspect_ratio' {aspect_clean}")
            elif parsed_res != (expected_w, expected_h):
                warnings.append(
                    f"'resolution' {res_raw} no es la estándar de {aspect_clean} "
                    f"({expected_w}x{expected_h}); se respetará la indicada"
                )

    if res_raw is None and aspect is None:
        warnings.append("sin 'resolution' ni 'aspect_ratio'; se usará 1080x1920 (9:16) por defecto")
    elif res_raw is None:
        warnings.append("sin 'resolution'; se usará la resolución estándar de 'aspect_ratio'")
    elif aspect is None:
        warnings.append("sin 'aspect_ratio'; el formato se deduce de 'resolution'")

    # --- modo short/long (opcional, debe ser coherente con la orientación) ---
    if "mode" in data:
        mode = data.get("mode")
        if not isinstance(mode, str) or mode.strip().lower() not in ("long", "short"):
            errors.append("'mode' inválido (usa 'long' o 'short')")
        else:
            mode_clean = mode.strip().lower()
            width, height = resolve_target_resolution(data)
            is_vertical = height > width
            if (mode_clean == "short" and not is_vertical) or (mode_clean == "long" and is_vertical):
                errors.append(
                    f"'mode' {mode_clean} contradice el formato "
                    f"{'9:16 vertical' if is_vertical else '16:9 horizontal'} del vídeo"
                )

    # --- escenas ---
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        errors.append("'scenes' debe ser una lista con al menos una escena")
        return errors, warnings

    pool = list_available_images(images_dir) if images_dir is not None else []
    if images_dir is not None and not images_dir.is_dir():
        errors.append(f"no existe el directorio de imágenes: assets/{profile_name}/images/")
    elif images_dir is not None and not pool:
        errors.append(f"no hay imágenes en assets/{profile_name}/images/")

    seen_ids: set[Any] = set()
    for idx, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            errors.append(f"escena {idx}: debe ser un objeto JSON")
            continue

        scene_id = scene.get("id")
        if scene_id is not None:
            if scene_id in seen_ids:
                warnings.append(f"escena {idx}: 'id' duplicado ({scene_id!r})")
            seen_ids.add(scene_id)

        narration = scene.get("narration")
        if not isinstance(narration, str) or not narration.strip():
            errors.append(f"escena {idx}: 'narration' vacía o inválida")
        elif not _PRONOUNCEABLE_RE.search(narration):
            errors.append(f"escena {idx}: 'narration' no contiene texto pronunciable")

        animation = scene.get("animation")
        if not isinstance(animation, str) or not animation.strip():
            errors.append(
                f"escena {idx}: falta 'animation' (usa una de: {', '.join(SUPPORTED_ANIMATIONS)})"
            )
        elif animation.strip().lower() not in SUPPORTED_ANIMATIONS:
            errors.append(
                f"escena {idx}: animación no soportada '{animation}' "
                f"(usa una de: {', '.join(SUPPORTED_ANIMATIONS)})"
            )

        image_file = scene.get("image_file")
        if not isinstance(image_file, str) or not image_file.strip():
            errors.append(f"escena {idx}: falta 'image_file'")
            continue

        # Si el perfil no es válido o no hay carpeta de imágenes, ya se reportó arriba.
        if images_dir is None or not images_dir.is_dir():
            continue

        image_file = image_file.strip()
        found = resolve_image(image_file, images_dir, pool) is not None
        if not found:
            message = (
                f"escena {idx}: imagen no encontrada '{image_file}' "
                f"en assets/{profile_name}/images/"
            )
            if allow_image_fallback:
                if pool:
                    warnings.append(
                        message + " (se usará una imagen del pool por --allow-image-fallback)"
                    )
            else:
                errors.append(message)

    return errors, warnings


def validate_script_file(
    script_path: Path,
    root: Path,
    allow_image_fallback: bool = False,
) -> tuple[Any, list[str], list[str]]:
    """Carga y valida un guion. Devuelve (data | None, errores, avisos)."""
    script_path = Path(script_path)
    try:
        # utf-8-sig acepta tanto UTF-8 sin BOM como archivos guardados por PowerShell/Notepad con BOM.
        raw = script_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return None, [f"no se pudo leer el guion: {exc}"], []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, [f"JSON inválido (línea {exc.lineno}, columna {exc.colno}): {exc.msg}"], []

    errors, warnings = validate_script_data(
        data, script_path, root, allow_image_fallback=allow_image_fallback
    )
    return data, errors, warnings
