"""Catálogo de voces neuronales de Edge TTS recomendadas para español.

La app usa este catálogo en el selector «Voz» de la sección Narración. La voz
elegida se guarda en el guion (`"voice": "es-MX-JorgeNeural"`) y sobrescribe la
voz del perfil solo para ese vídeo; el perfil sigue siendo el valor por defecto.
"""
from __future__ import annotations

# (id de Edge TTS, etiqueta visible en la app)
EDGE_VOICES: list[tuple[str, str]] = [
    ("es-MX-JorgeNeural", "Jorge · México (masculina, natural)"),
    ("es-MX-DaliaNeural", "Dalia · México (femenina, natural)"),
    ("es-ES-AlvaroNeural", "Álvaro · España (masculina, natural)"),
    ("es-ES-ElviraNeural", "Elvira · España (femenina, natural)"),
    ("es-CO-GonzaloNeural", "Gonzalo · Colombia (masculina, pausada)"),
    ("es-CO-SalomeNeural", "Salomé · Colombia (femenina, pausada)"),
    ("es-AR-TomasNeural", "Tomás · Argentina (masculina)"),
    ("es-US-AlonsoNeural", "Alonso · Latino neutro (masculina)"),
    ("es-US-PalomaNeural", "Paloma · Latino neutro (femenina)"),
]

DEFAULT_VOICE = "es-MX-JorgeNeural"

_BY_ID = dict(EDGE_VOICES)


def voice_label(voice_id: str | None) -> str:
    """Devuelve la etiqueta visible para un id de voz (o el propio id si es personalizada)."""
    raw = str(voice_id or "").strip()
    if raw in _BY_ID:
        return _BY_ID[raw]
    return f"Personalizada ({raw})" if raw else _BY_ID[DEFAULT_VOICE]


def voice_id(label_or_id: str | None, fallback: str | None = None) -> str:
    """Convierte una etiqueta (o id) del selector al id real de Edge TTS."""
    raw = str(label_or_id or "").strip()
    for vid, label in EDGE_VOICES:
        if raw == vid or raw == label:
            return vid
    if raw.startswith("Personalizada (") and raw.endswith(")"):
        inner = raw[len("Personalizada ("):-1].strip()
        if inner:
            return inner
    return str(fallback or DEFAULT_VOICE).strip() or DEFAULT_VOICE


def voice_labels(current_id: str | None = None) -> list[str]:
    """Etiquetas del selector; incluye la voz actual del perfil si no está en el catálogo."""
    labels = [label for _, label in EDGE_VOICES]
    raw = str(current_id or "").strip()
    if raw and raw not in _BY_ID:
        labels.append(f"Personalizada ({raw})")
    return labels
