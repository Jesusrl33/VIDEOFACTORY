"""Síntesis de voz con proveedores intercambiables, reintentos, fallback y caché.

Orden de proveedores:
1. `tts_provider` del perfil (por defecto "edge").
2. `tts_fallback` del perfil (lista o texto). Si la clave no existe y el
   proveedor principal no es "edge", se usa ["edge"] como red de seguridad.
   Para desactivar el fallback, define `"tts_fallback": []` explícitamente.

Los errores HTTP se traducen a mensajes claros (cuota, permisos, key inválida...)
y nunca se imprime ni se incluye la API key en los mensajes.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import edge_tts
import httpx
from dotenv import load_dotenv

from paths import data_dir, ensure_ffmpeg_on_path
from validation import SUPPORTED_PROVIDERS

load_dotenv(data_dir() / ".env")
ensure_ffmpeg_on_path()

RETRY_BACKOFF_SECONDS = 1.5
MAX_RETRY_DELAY_SECONDS = 15.0

_STATUS_HINTS = {
    "quota_exceeded": "sin créditos o cuota agotada",
    "insufficient_quota": "sin créditos o cuota agotada",
    "missing_permissions": "la API key no tiene permisos suficientes para este endpoint",
    "invalid_api_key": "API key inválida",
    "voice_not_found": "voz no encontrada",
    "not_found": "recurso no encontrado",
    "too_many_concurrent_requests": "demasiadas peticiones simultáneas",
    "rate_limit_exceeded": "límite de peticiones alcanzado",
    "missing_api_key": "falta la API key en el entorno",
    "network_error": "error de red",
}


class TTSProviderError(RuntimeError):
    """Error de un proveedor TTS con detalle seguro (sin secretos)."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        retriable: bool = False,
        retry_after: float | None = None,
    ):
        self.provider = provider
        self.detail = message
        self.status_code = status_code
        self.code = code
        self.retriable = retriable
        self.retry_after = retry_after
        super().__init__(f"{provider}: {message}")


def _sanitize(text: str, api_key: str | None) -> str:
    cleaned = " ".join(str(text or "").split())
    if api_key:
        cleaned = cleaned.replace(api_key, "<redacted>")
    return cleaned[:400]


def _retry_after_from_response(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("retry-after") or resp.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None


def _parse_elevenlabs_error(resp: httpx.Response, api_key: str) -> tuple[str | None, str]:
    code: str | None = None
    message = ""
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, dict):
            code = detail.get("status") or detail.get("code")
            message = str(detail.get("message") or detail.get("msg") or "")
        elif isinstance(detail, str):
            message = detail
            code = payload.get("code")
        elif isinstance(payload.get("message"), str):
            message = payload["message"]
            code = payload.get("code") or payload.get("status")
    if not message:
        message = resp.text or ""
    return (str(code) if code is not None else None), _sanitize(message, api_key)


def _parse_openai_error(resp: httpx.Response, api_key: str) -> tuple[str | None, str]:
    code: str | None = None
    message = ""
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            code = err.get("code") or err.get("type")
            message = str(err.get("message") or "")
        elif isinstance(payload.get("message"), str):
            message = payload["message"]
            code = payload.get("code") or payload.get("type")
    if not message:
        message = resp.text or ""
    return (str(code) if code is not None else None), _sanitize(message, api_key)


def _http_error(
    provider: str,
    resp: httpx.Response,
    api_key: str,
    code: str | None,
    message: str,
) -> TTSProviderError:
    hint = _STATUS_HINTS.get(str(code or ""), "")
    header = hint or "error de la API"
    code_part = f", {code}" if code else ""
    full = f"{header} [HTTP {resp.status_code}{code_part}]"
    if message:
        full += f": {message}"
    retriable = resp.status_code == 429 or resp.status_code >= 500
    return TTSProviderError(
        provider,
        full,
        status_code=resp.status_code,
        code=code,
        retriable=retriable,
        retry_after=_retry_after_from_response(resp),
    )


async def _synth_edge(text: str, profile: dict, out_mp3: Path):
    communicate = edge_tts.Communicate(
        text=text,
        voice=profile.get("voice", "es-CO-GonzaloNeural"),
        rate=profile.get("rate", "-4%"),
        pitch=profile.get("pitch", "-8Hz"),
    )
    try:
        await communicate.save(str(out_mp3))
    except Exception as exc:  # noqa: BLE001 - se normaliza para el bucle de reintentos
        raise TTSProviderError(
            "edge",
            f"error de síntesis: {type(exc).__name__}: {_sanitize(str(exc), None)}",
            code="network_error",
            retriable=True,
        ) from exc


async def _synth_elevenlabs(text: str, profile: dict, out_mp3: Path):
    api_key = (os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    if not api_key:
        raise TTSProviderError(
            "elevenlabs",
            "falta la variable de entorno ELEVENLABS_API_KEY "
            "(configúrala en .env o en las variables de entorno de Windows)",
            code="missing_api_key",
        )

    voice_id = profile.get("elevenlabs_voice_id", "pNInz6obpgDQGcFmaJgB")
    model_id = profile.get("elevenlabs_model_id", "eleven_multilingual_v2")

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text,
        "model_id": model_id,
        "voice_settings": {
            "stability": profile.get("stability", 0.45),
            "similarity_boost": profile.get("similarity_boost", 0.75),
            "style": profile.get("style", 0.25),
            "use_speaker_boost": True,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TTSProviderError(
            "elevenlabs",
            f"error de red: {type(exc).__name__}",
            code="network_error",
            retriable=True,
        ) from exc

    if resp.status_code == 200:
        if not resp.content:
            raise TTSProviderError("elevenlabs", "la API devolvió audio vacío", code="empty_response")
        out_mp3.write_bytes(resp.content)
        return

    code, message = _parse_elevenlabs_error(resp, api_key)
    raise _http_error("elevenlabs", resp, api_key, code, message)


async def _synth_openai(text: str, profile: dict, out_mp3: Path):
    api_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if not api_key:
        raise TTSProviderError(
            "openai",
            "falta la variable de entorno OPENAI_API_KEY "
            "(configúrala en .env o en las variables de entorno de Windows)",
            code="missing_api_key",
        )

    url = "https://api.openai.com/v1/audio/speech"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": profile.get("openai_model", "gpt-4o-mini-tts"),
        "voice": profile.get("openai_voice", "onyx"),
        "input": text,
        "instructions": profile.get(
            "voice_instructions",
            "Habla en español con voz grave, serena, cercana y reflexiva, como un narrador de historias bíblicas en YouTube. Pausas naturales y firmeza, sin sonar robótico."
        ),
        "response_format": "mp3",
    }

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TTSProviderError(
            "openai",
            f"error de red: {type(exc).__name__}",
            code="network_error",
            retriable=True,
        ) from exc

    if resp.status_code == 200:
        if not resp.content:
            raise TTSProviderError("openai", "la API devolvió audio vacío", code="empty_response")
        out_mp3.write_bytes(resp.content)
        return

    code, message = _parse_openai_error(resp, api_key)
    raise _http_error("openai", resp, api_key, code, message)


async def _call_provider(provider: str, text: str, profile: dict, out_mp3: Path) -> None:
    if provider == "edge":
        await _synth_edge(text, profile, out_mp3)
    elif provider == "elevenlabs":
        await _synth_elevenlabs(text, profile, out_mp3)
    elif provider == "openai":
        await _synth_openai(text, profile, out_mp3)
    else:
        raise TTSProviderError(
            provider,
            f"proveedor no soportado; usa: {', '.join(SUPPORTED_PROVIDERS)}",
            code="unsupported_provider",
        )


def _max_attempts(profile: dict) -> int:
    raw = profile.get("tts_max_attempts", 3)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 3
    return max(1, min(value, 5))


async def _synth_with_retries(provider: str, text: str, profile: dict, out_mp3: Path) -> None:
    attempts = _max_attempts(profile)
    for attempt in range(attempts):
        try:
            await _call_provider(provider, text, profile, out_mp3)
            return
        except TTSProviderError as exc:
            if not exc.retriable or attempt >= attempts - 1:
                raise
            delay = exc.retry_after
            if delay is None:
                delay = RETRY_BACKOFF_SECONDS * (2 ** attempt)
            await asyncio.sleep(min(max(delay, 0.0), MAX_RETRY_DELAY_SECONDS))
        except Exception as exc:  # noqa: BLE001 - errores inesperados se reintentan y normalizan
            wrapped = TTSProviderError(
                provider,
                f"error inesperado: {type(exc).__name__}: {_sanitize(str(exc), None)}",
                code="unexpected_error",
                retriable=True,
            )
            if attempt >= attempts - 1:
                raise wrapped from exc
            await asyncio.sleep(min(RETRY_BACKOFF_SECONDS * (2 ** attempt), MAX_RETRY_DELAY_SECONDS))


def _provider_chain(profile: dict) -> list[str]:
    primary = (profile.get("tts_provider") or "edge").strip().lower()
    if primary not in SUPPORTED_PROVIDERS:
        raise TTSProviderError(
            primary,
            f"proveedor no soportado '{primary}'; usa: {', '.join(SUPPORTED_PROVIDERS)}",
            code="unsupported_provider",
        )

    if "tts_fallback" in profile:
        fallbacks_raw = profile.get("tts_fallback") or []
    else:
        fallbacks_raw = ["edge"] if primary != "edge" else []
    if isinstance(fallbacks_raw, str):
        fallbacks_raw = [fallbacks_raw]
    chain = [primary]
    for item in fallbacks_raw:
        name = str(item or "").strip().lower()
        if not name or name in chain:
            continue
        if name not in SUPPORTED_PROVIDERS:
            raise TTSProviderError(
                name,
                f"'tts_fallback' contiene un proveedor no soportado '{name}'; "
                f"usa: {', '.join(SUPPORTED_PROVIDERS)}",
                code="unsupported_provider",
            )
        chain.append(name)
    return chain


def _cache_key(provider: str, text: str, profile: dict) -> str:
    if provider == "edge":
        params = {
            "voice": profile.get("voice", "es-CO-GonzaloNeural"),
            "rate": profile.get("rate", "-4%"),
            "pitch": profile.get("pitch", "-8Hz"),
        }
    elif provider == "elevenlabs":
        params = {
            "voice_id": profile.get("elevenlabs_voice_id", "pNInz6obpgDQGcFmaJgB"),
            "model_id": profile.get("elevenlabs_model_id", "eleven_multilingual_v2"),
            "stability": profile.get("stability", 0.45),
            "similarity_boost": profile.get("similarity_boost", 0.75),
            "style": profile.get("style", 0.25),
        }
    elif provider == "openai":
        params = {
            "model": profile.get("openai_model", "gpt-4o-mini-tts"),
            "voice": profile.get("openai_voice", "onyx"),
            "instructions": profile.get(
                "voice_instructions",
                "Habla en español con voz grave, serena, cercana y reflexiva, como un narrador de historias bíblicas en YouTube. Pausas naturales y firmeza, sin sonar robótico.",
            ),
        }
    else:
        params = {}

    blob = json.dumps(
        {"provider": provider, "text": text, "params": params},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def _probe_duration(audio_path: Path) -> float:
    try:
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return 0.0
    if probe.returncode != 0:
        return 0.0
    try:
        return float(probe.stdout.strip())
    except ValueError:
        return 0.0


def _atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst.with_name(dst.name + ".tmp")
    shutil.copyfile(src, tmp_dst)
    os.replace(tmp_dst, dst)


async def synthesize_speech(
    text: str,
    profile: dict,
    out_mp3: Path,
    *,
    cache_dir: Path | None = None,
    disabled_providers: dict[str, str] | None = None,
) -> dict:
    """Sintetiza `text` y lo guarda en `out_mp3`.

    Devuelve un resumen: {"provider", "cached", "fallback_from", "primary_error",
    "primary_detail"}. Si el proveedor principal falla, prueba los de
    `tts_fallback` en orden.

    `disabled_providers` permite saltar proveedores que ya fallaron en frases
    anteriores de la misma ejecución (p. ej. ElevenLabs sin créditos): se evita
    repetir el mismo error en cada frase. La caché se consulta antes de saltar.
    """
    text = " ".join((text or "").split())
    if not text:
        raise ValueError("El texto a sintetizar está vacío")

    out_mp3 = Path(out_mp3)
    cache_dir = Path(cache_dir) if cache_dir is not None else None
    disabled = disabled_providers or {}
    chain = _provider_chain(profile)
    primary = chain[0]
    errors: list[TTSProviderError] = []

    for idx, provider in enumerate(chain):
        cache_path = (cache_dir / f"{_cache_key(provider, text, profile)}.mp3") if cache_dir else None
        fallback_from = primary if idx > 0 else None
        primary_error = str(errors[0]) if errors else None
        primary_detail = errors[0].detail if errors else None

        if cache_path is not None and cache_path.is_file() and cache_path.stat().st_size > 0:
            _atomic_copy(cache_path, out_mp3)
            return {
                "provider": provider,
                "cached": True,
                "fallback_from": fallback_from,
                "primary_error": primary_error,
                "primary_detail": primary_detail,
            }

        if provider in disabled:
            errors.append(TTSProviderError(provider, str(disabled[provider]), code="provider_disabled"))
            continue

        tmp_mp3 = out_mp3.with_name(out_mp3.stem + ".part.mp3")
        tmp_mp3.unlink(missing_ok=True)
        try:
            await _synth_with_retries(provider, text, profile, tmp_mp3)
            duration = _probe_duration(tmp_mp3)
            if duration <= 0:
                raise TTSProviderError(
                    provider,
                    "el audio generado está vacío o es inválido",
                    code="invalid_audio",
                )

            if cache_path is not None:
                cache_dir.mkdir(parents=True, exist_ok=True)
                # Nombre único: varias frases se sintetizan en paralelo y pueden
                # compartir la misma clave de caché (frases repetidas).
                cache_tmp = cache_path.with_name(
                    f"{cache_path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
                )
                shutil.copyfile(tmp_mp3, cache_tmp)
                os.replace(cache_tmp, cache_path)
                tmp_mp3.unlink(missing_ok=True)
                _atomic_copy(cache_path, out_mp3)
            else:
                os.replace(tmp_mp3, out_mp3)

            return {
                "provider": provider,
                "cached": False,
                "fallback_from": fallback_from,
                "primary_error": primary_error,
                "primary_detail": primary_detail,
            }
        except Exception as exc:  # noqa: BLE001 - se intenta el siguiente proveedor
            tmp_mp3.unlink(missing_ok=True)
            error = exc if isinstance(exc, TTSProviderError) else TTSProviderError(
                provider,
                f"{type(exc).__name__}: {_sanitize(str(exc), None)}",
                code="unexpected_error",
            )
            errors.append(error)

    summary = " | ".join(str(err) for err in errors)
    raise TTSProviderError(
        primary,
        f"todos los proveedores TTS fallaron: {summary}",
        code="all_providers_failed",
    )
