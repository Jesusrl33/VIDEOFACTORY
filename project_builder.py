"""Construcción de proyectos (guion + assets) para la app de escritorio y CLI.

Flujo típico desde la app:
  1. `create_project(...)` copia las imágenes/música elegidas a la biblioteca del
     perfil, crea `input_scripts/<slug>.json` y devuelve (ruta_guion, data).
  2. `main.build_video(ruta_guion, ...)` sintetiza, renderiza y exporta metadata.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path

from paths import ensure_user_data
from validation import ASPECT_RESOLUTIONS, IMAGE_EXTENSIONS, sanitize_slug

DEFAULT_ANIMATION_CYCLE = (
    "slow_zoom_in",
    "subtle_breathing_zoom",
    "gentle_drift_up",
    "slow_pan_right",
    "slow_zoom_out",
)
MUSIC_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
DEFAULT_PROFILE = "generico"
DEFAULT_PAUSE_PHRASES = 0.30
DEFAULT_PAUSE_SCENES = 0.55
DEFAULT_MUSIC_VOLUME_DB = -14.0
DEFAULT_MUSIC_FADE_IN = 2.0
DEFAULT_MUSIC_FADE_OUT = 3.0

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SCENE_SPLIT_RE = re.compile(r"\r?\n\s*\r?\n+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.?!…])\s+")


def default_profile_for(root: Path | None = None) -> str:
    """Perfil por defecto: 'generico' si existe; si no, uno válido del proyecto."""
    base = Path(root).resolve() if root is not None else ensure_user_data()
    available = sorted(p.stem for p in (base / "profiles").glob("*.json"))
    for preferred in (DEFAULT_PROFILE, "religioso"):
        if preferred in available:
            return preferred
    return available[0] if available else DEFAULT_PROFILE


def slugify_title(title: str) -> str:
    """'Oración de paz y confianza' -> 'oracion_de_paz_y_confianza'."""
    raw = str(title or "").strip()
    ascii_text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    slug = sanitize_slug(ascii_text).lower()
    slug = re.sub(r"[_-]{2,}", "_", slug).strip("_-")
    return slug[:64].strip("_-")


def unique_slug(base: str, scripts_dir: Path, *, reserved: set[str] | None = None) -> str:
    reserved = reserved or set()
    scripts_dir = Path(scripts_dir)
    base = sanitize_slug(base) or f"video_{datetime.now():%Y%m%d_%H%M%S}"
    candidate = base
    counter = 2
    while (scripts_dir / f"{candidate}.json").exists() or candidate in reserved:
        candidate = f"{base}_{counter}"
        counter += 1
    return candidate


def split_text_into_scenes(text: str, *, max_chars: int = 260) -> list[str]:
    """Convierte el texto del usuario en narraciones de escena.

    - Si hay párrafos separados por líneas en blanco: cada párrafo es una escena.
    - Si todo es un solo bloque: agrupa las frases de 2 en 2 (o hasta ~max_chars).
    """
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return []

    blocks = [" ".join(block.split()) for block in _SCENE_SPLIT_RE.split(raw) if block.strip()]
    if len(blocks) > 1:
        return blocks

    block = blocks[0]
    sentences = [part.strip() for part in _SENTENCE_SPLIT_RE.split(block) if part.strip()]
    if len(sentences) <= 1:
        return [block]

    scenes: list[str] = []
    current: list[str] = []
    current_len = 0
    for sentence in sentences:
        extra = len(sentence) + (1 if current else 0)
        if current and (len(current) >= 2 or current_len + extra > max_chars):
            scenes.append(" ".join(current))
            current = []
            current_len = 0
            extra = len(sentence)
        current.append(sentence)
        current_len += extra
    if current:
        scenes.append(" ".join(current))
    return scenes


def _safe_filename(name: str) -> str:
    path = Path(name)
    stem = _SAFE_NAME_RE.sub("_", path.stem).strip("._-") or "archivo"
    suffix = path.suffix.lower()
    return f"{stem[:60]}{suffix}"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _import_asset(
    src_raw: str | Path,
    dest_dir: Path,
    *,
    prefix: str,
    allowed_extensions: set[str],
    kind_label: str,
    allow_in_place: bool = False,
) -> str:
    src = Path(src_raw).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"{kind_label} no encontrado: {src_raw}")
    if src.suffix.lower() not in allowed_extensions:
        allowed = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"Formato de {kind_label.lower()} no soportado: {src.suffix} (usa: {allowed})")

    dest_dir = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)

    if allow_in_place:
        try:
            rel = src.relative_to(dest_dir)
        except ValueError:
            rel = None
        if rel is not None and len(rel.parts) == 1:
            return src.name

    safe = _safe_filename(src.name)
    src_hash = _sha256(src)
    dest = dest_dir / f"{prefix}_{safe}"
    counter = 2
    while dest.exists():
        if dest.is_file() and _sha256(dest) == src_hash:
            return dest.name
        dest = dest_dir / f"{prefix}_{counter}_{safe}"
        counter += 1
    shutil.copyfile(src, dest)
    return dest.name


def import_image_files(
    files: list[str | Path],
    *,
    profile_name: str,
    slug: str,
    root: Path,
) -> list[str]:
    """Copia las imágenes/GIF a assets/<perfil>/images/ y devuelve sus nombres finales."""
    root = Path(root)
    images_dir = root / "assets" / profile_name / "images"
    imported: list[str] = []
    by_source_hash: dict[str, str] = {}
    for idx, raw in enumerate(files, start=1):
        src = Path(raw).expanduser()
        if not src.is_file():
            raise FileNotFoundError(f"Imagen no encontrada: {raw}")
        if src.suffix.lower() not in IMAGE_EXTENSIONS:
            allowed = ", ".join(sorted(IMAGE_EXTENSIONS))
            raise ValueError(f"Formato de imagen no soportado: {src.suffix} (usa: {allowed})")
        src_hash = _sha256(src.resolve())
        if src_hash in by_source_hash:
            imported.append(by_source_hash[src_hash])
            continue
        name = _import_asset(
            src,
            images_dir,
            prefix=f"{slug}_{idx:02d}",
            allowed_extensions=IMAGE_EXTENSIONS,
            kind_label="Imagen",
            allow_in_place=True,
        )
        by_source_hash[src_hash] = name
        imported.append(name)
    return imported


def import_music_file(file: str | Path, *, profile_name: str, slug: str, root: Path) -> str:
    """Copia la música a assets/<perfil>/music/ y devuelve la ruta relativa al repo."""
    root = Path(root)
    music_dir = root / "assets" / profile_name / "music"
    name = _import_asset(
        file,
        music_dir,
        prefix=slug,
        allowed_extensions=MUSIC_EXTENSIONS,
        kind_label="Archivo de música",
    )
    return f"assets/{profile_name}/music/{name}"


def build_script_dict(
    *,
    title: str,
    text: str,
    images: list[str],
    slug: str,
    profile: str = "",
    aspect: str = "16:9",
    animations: list[str] | None = None,
    subtitles: bool = True,
    music_file: str | None = None,
    music_volume_db: float = DEFAULT_MUSIC_VOLUME_DB,
    music_fade_in: float = DEFAULT_MUSIC_FADE_IN,
    music_fade_out: float = DEFAULT_MUSIC_FADE_OUT,
    pause_between_phrases: float = DEFAULT_PAUSE_PHRASES,
    pause_between_scenes: float = DEFAULT_PAUSE_SCENES,
    voice: str | None = None,
    rate: str | None = None,
    pitch: str | None = None,
    subtitle_size: str | None = None,
    subtitle_color: str | None = None,
) -> dict:
    aspect = str(aspect or "").strip()
    if aspect not in ASPECT_RESOLUTIONS:
        raise ValueError("'aspect' debe ser '16:9' o '9:16'")
    width, height = ASPECT_RESOLUTIONS[aspect]

    narrations = split_text_into_scenes(text)
    if not narrations:
        raise ValueError("La narración está vacía")
    if not images:
        raise ValueError("Añade al menos una imagen o GIF")
    if not str(title or "").strip():
        raise ValueError("Escribe un título para el vídeo")

    scenes: list[dict] = []
    for idx, narration in enumerate(narrations):
        animation = (
            animations[idx]
            if animations and idx < len(animations)
            else DEFAULT_ANIMATION_CYCLE[idx % len(DEFAULT_ANIMATION_CYCLE)]
        )
        scenes.append({
            "id": idx + 1,
            "narration": narration,
            "image_file": images[idx % len(images)],
            "animation": animation,
        })

    data: dict = {
        "slug": slug,
        "title": str(title).strip(),
        "profile": profile or DEFAULT_PROFILE,
        "mode": "short" if height > width else "long",
        "aspect_ratio": aspect,
        "resolution": f"{width}x{height}",
        "subtitles": bool(subtitles),
        "pause_between_phrases": float(pause_between_phrases),
        "pause_between_scenes": float(pause_between_scenes),
        "scenes": scenes,
    }
    if music_file:
        data.update({
            "music_file": music_file,
            "music_volume_db": float(music_volume_db),
            "music_fade_in": float(music_fade_in),
            "music_fade_out": float(music_fade_out),
        })
    # Voz elegida en la app para este vídeo (opcional; sobrescribe la del perfil).
    for key, value in (("voice", voice), ("rate", rate), ("pitch", pitch)):
        if value is not None and str(value).strip():
            data[key] = str(value).strip()
    # Estilo de subtítulos elegido en la app (solo si no es el valor por defecto).
    if subtitle_size and str(subtitle_size).strip().lower() not in ("", "normal"):
        data["subtitle_size"] = str(subtitle_size).strip().lower()
    if subtitle_color and str(subtitle_color).strip().lower() not in ("", "white"):
        data["subtitle_color"] = str(subtitle_color).strip().lower()
    return data


def create_project(
    *,
    title: str,
    text: str,
    image_files: list[str | Path],
    music_file: str | Path | None = None,
    profile: str | None = None,
    aspect: str = "16:9",
    subtitles: bool = True,
    music_volume_db: float = DEFAULT_MUSIC_VOLUME_DB,
    pause_between_phrases: float = DEFAULT_PAUSE_PHRASES,
    pause_between_scenes: float = DEFAULT_PAUSE_SCENES,
    voice: str | None = None,
    rate: str | None = None,
    pitch: str | None = None,
    subtitle_size: str | None = None,
    subtitle_color: str | None = None,
    slug: str | None = None,
    root: Path | None = None,
    scripts_dir: Path | None = None,
) -> tuple[Path, dict]:
    """Crea el guion JSON y copia los assets necesarios. Devuelve (script_path, data)."""
    root = Path(root).resolve() if root is not None else ensure_user_data()
    scripts_dir = Path(scripts_dir) if scripts_dir is not None else root / "input_scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    profile = str(profile).strip() if profile else default_profile_for(root)
    if not (root / "profiles" / f"{profile}.json").is_file():
        raise FileNotFoundError(f"No existe el perfil '{profile}' en profiles/")

    if not str(title or "").strip():
        raise ValueError("Escribe un título para el vídeo")
    if not str(text or "").strip():
        raise ValueError("Escribe la narración del vídeo")
    if not image_files:
        raise ValueError("Añade al menos una imagen o GIF")

    base = sanitize_slug(slug).lower() if slug else slugify_title(title)
    if not base:
        base = f"video_{datetime.now():%Y%m%d_%H%M%S}"
    final_slug = unique_slug(base, scripts_dir)

    images = import_image_files(image_files, profile_name=profile, slug=final_slug, root=root)
    music_rel = (
        import_music_file(music_file, profile_name=profile, slug=final_slug, root=root)
        if music_file
        else None
    )

    data = build_script_dict(
        title=title,
        text=text,
        images=images,
        slug=final_slug,
        profile=profile,
        aspect=aspect,
        subtitles=subtitles,
        music_file=music_rel,
        music_volume_db=music_volume_db,
        pause_between_phrases=pause_between_phrases,
        pause_between_scenes=pause_between_scenes,
        voice=voice,
        rate=rate,
        pitch=pitch,
        subtitle_size=subtitle_size,
        subtitle_color=subtitle_color,
    )
    script_path = scripts_dir / f"{final_slug}.json"
    script_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return script_path, data
