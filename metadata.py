"""Metadata para YouTube: título, descripción y etiquetas listos para copiar/pegar."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

TITLE_MAX = 100
TAGS_MAX = 500
DESCRIPTION_EXCERPT_MAX = 420

DEFAULT_HASHTAGS = ("#video", "#contenido")
SHORT_HASHTAGS = ("#Shorts", "#video", "#contenido")
DEFAULT_TAGS = ("video", "contenido", "español")
DEFAULT_CTA = "Suscríbete al canal para ver más vídeos."
DEFAULT_CATEGORY_ID = "22"  # People & Blogs (genérica); cada perfil puede cambiarla


def _clean(text: object) -> str:
    return " ".join(str(text or "").split())


def truncate_at_word(text: str, limit: int, ellipsis: str = "…") -> str:
    """Recorta respetando palabras y sin superar `limit` caracteres."""
    text = _clean(text)
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    cut = text[: max(1, limit - len(ellipsis))]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + ellipsis


def normalize_hashtags(values: object) -> list[str]:
    """Normaliza a ['#Palabra', ...] sin duplicados (sin distinguir mayúsculas)."""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        token = re.sub(r"[^\w]", "", str(value or ""), flags=re.UNICODE)
        if not token:
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append("#" + token)
    return result


def _tag_key(token: str) -> str:
    """Clave sin mayúsculas ni acentos para no duplicar 'oracion'/'oración'."""
    ascii_text = unicodedata.normalize("NFKD", token).encode("ascii", "ignore").decode("ascii")
    return ascii_text.lower().strip()


def normalize_tags(values: object) -> list[str]:
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        token = _clean(value).replace(",", " ").strip("#").strip()
        token = re.sub(r"\s+", " ", token)
        if not token:
            continue
        key = _tag_key(token)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(token)
    return result


def _fit_tags(tags: list[str], limit: int = TAGS_MAX) -> list[str]:
    fitted: list[str] = []
    length = 0
    for tag in tags:
        extra = len(tag) + (2 if fitted else 0)
        if length + extra > limit:
            continue
        fitted.append(tag)
        length += extra
    return fitted


def _excerpt_from_scenes(data: dict, limit: int = DESCRIPTION_EXCERPT_MAX) -> str:
    narrations = []
    for scene in data.get("scenes") or []:
        if isinstance(scene, dict):
            text = _clean(scene.get("narration"))
            if text:
                narrations.append(text)
    full = " ".join(narrations)
    if len(full) <= limit:
        return full
    cut = full[:limit]
    sentence_end = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"), cut.rfind("…"))
    if sentence_end >= int(limit * 0.5):
        return cut[: sentence_end + 1].strip()
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + "…"


def build_youtube_metadata(
    data: dict,
    *,
    slug: str,
    width: int,
    height: int,
    duration: float,
    profile_name: str,
    profile: dict | None = None,
) -> dict:
    """Genera título, descripción y etiquetas para YouTube a partir del guion."""
    profile = profile or {}
    is_short = height > width or str(data.get("mode") or "").strip().lower() == "short"

    raw_title = _clean(data.get("title")) or _clean(slug.replace("_", " ").replace("-", " "))
    add_shorts = is_short and "#shorts" not in raw_title.lower()
    suffix = " #Shorts" if add_shorts else ""
    base_title = truncate_at_word(raw_title, TITLE_MAX - len(suffix), ellipsis="").rstrip()
    title = (base_title + suffix).strip()

    # Hashtags: guion > perfil > defaults neutros (el perfil "religioso" define los suyos).
    hashtags = normalize_hashtags(data.get("hashtags"))
    if not hashtags:
        hashtags = normalize_hashtags(profile.get("youtube_hashtags"))
    if not hashtags:
        hashtags = list(SHORT_HASHTAGS if is_short else DEFAULT_HASHTAGS)
    if is_short and "#shorts" not in {h.lower() for h in hashtags}:
        hashtags.insert(0, "#Shorts")
    hashtags = hashtags[:8]

    raw_tags: list[object] = []
    for key in ("tags", "hashtags"):
        value = data.get(key)
        if isinstance(value, list):
            raw_tags.extend(value)
        elif isinstance(value, str):
            raw_tags.append(value)
    profile_tags = profile.get("youtube_tags")
    if isinstance(profile_tags, list) and profile_tags:
        raw_tags.extend(profile_tags)
    else:
        raw_tags.extend(DEFAULT_TAGS)
    raw_tags.extend(h.strip().lstrip("#") for h in hashtags)
    tags = _fit_tags(normalize_tags(raw_tags), TAGS_MAX)

    cta_raw = profile.get("youtube_cta")
    cta = _clean(cta_raw) if isinstance(cta_raw, str) and cta_raw.strip() else DEFAULT_CTA
    prefix_raw = profile.get("youtube_excerpt_prefix", "")
    excerpt_prefix = prefix_raw if isinstance(prefix_raw, str) else ""
    custom_description = str(data.get("description") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if custom_description:
        description = custom_description
    else:
        excerpt = _excerpt_from_scenes(data)
        parts = [base_title or title]
        if excerpt:
            parts.append(excerpt_prefix + excerpt)
        parts.append(" ".join(hashtags))
        parts.append(cta)
        description = "\n\n".join(parts)

    if hashtags and not any(h.lower() in description.lower() for h in hashtags):
        description = description.rstrip() + "\n\n" + " ".join(hashtags)

    raw_category = profile.get("youtube_category_id")
    category_id = (
        raw_category.strip()
        if isinstance(raw_category, str) and raw_category.strip().isdigit()
        else DEFAULT_CATEGORY_ID
    )

    return {
        "slug": slug,
        "video_file": f"{slug}.mp4",
        "kind": "short" if is_short else "long",
        "aspect_ratio": "9:16" if is_short else "16:9",
        "resolution": f"{width}x{height}",
        "duration_seconds": round(float(duration), 2),
        "profile": profile_name,
        "title": title,
        "description": description,
        "hashtags": hashtags,
        "tags": tags,
        "tags_string": ", ".join(tags),
        "made_for_kids": bool(data.get("made_for_kids", False)),
        "language": data.get("language") if isinstance(data.get("language"), str) else "es",
        "category_id": category_id,
    }


def format_metadata_text(meta: dict) -> str:
    """Versión de texto para copiar y pegar en YouTube Studio."""
    kind_label = "Short (9:16)" if meta.get("kind") == "short" else "Vídeo largo (16:9)"
    title = meta.get("title", "")
    description = meta.get("description", "")
    tags_string = meta.get("tags_string", "")
    return (
        f"ARCHIVO: {meta.get('video_file', '')}\n"
        f"FORMATO: {kind_label} · {meta.get('resolution', '')} · "
        f"{meta.get('duration_seconds', 0)} s\n"
        f"PERFIL: {meta.get('profile', '')}\n"
        f"PARA NIÑOS: {'sí' if meta.get('made_for_kids') else 'no'}\n"
        "\n"
        f"TÍTULO ({len(title)}/{TITLE_MAX})\n"
        f"{title}\n"
        "\n"
        "DESCRIPCIÓN\n"
        f"{description}\n"
        "\n"
        f"ETIQUETAS ({len(tags_string)}/{TAGS_MAX})\n"
        f"{tags_string}\n"
    )


def write_youtube_metadata(out_dir: Path, meta: dict) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    json_path = out_dir / "youtube.json"
    txt_path = out_dir / "youtube.txt"
    json_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    txt_path.write_text(format_metadata_text(meta), encoding="utf-8")
    return json_path, txt_path
