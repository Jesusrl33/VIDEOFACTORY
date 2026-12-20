"""Subida opcional de vídeos a YouTube (OAuth2 de escritorio + YouTube Data API v3).

Requisitos por parte del usuario (una sola vez):
  1. Crear un proyecto en Google Cloud y habilitar "YouTube Data API v3".
  2. Crear un ID de cliente OAuth de tipo "Aplicación de escritorio" y descargar
     el JSON. La app lo guarda como `youtube_client_secret.json` junto al .exe
     (o en la raíz del repo en desarrollo).
  3. Conectar la cuenta desde la propia app (se abre el navegador) o con:
        python youtube_uploader.py --connect

El token de acceso/refresco se guarda solo en `.youtube_token.json` (local).
Nunca se imprimen claves ni tokens.

Uso por línea de comandos:
    python youtube_uploader.py --status
    python youtube_uploader.py --connect
    python youtube_uploader.py output\\<slug>  [--privacy private|unlisted|public]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable

import requests
from dotenv import load_dotenv

from paths import data_dir, ensure_user_data

AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
UPLOAD_URI = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
CLIENT_SECRET_FILENAME = "youtube_client_secret.json"
TOKEN_FILENAME = ".youtube_token.json"
DEFAULT_TIMEOUT = 300
CHUNK_SIZE = 4 * 1024 * 1024  # múltiplo de 256 KiB, exigido por la subida reanudable
VALID_PRIVACY = ("private", "unlisted", "public")
_LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")

load_dotenv(data_dir() / ".env")


class YouTubeError(RuntimeError):
    """Error general de YouTube (red, API, credenciales)."""

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.code = code


class YouTubeAuthError(YouTubeError):
    """Falta configuración, cuenta no conectada o autorización caducada."""


class YouTubeUploadError(YouTubeError):
    """Fallo durante la subida del vídeo."""


# --------------------------------------------------------------------- utilidades
def _base(base: Path | str | None = None) -> Path:
    return Path(base) if base is not None else data_dir()


def client_secret_path(base: Path | str | None = None) -> Path:
    return _base(base) / CLIENT_SECRET_FILENAME


def token_path(base: Path | str | None = None) -> Path:
    return _base(base) / TOKEN_FILENAME


def _read_json(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("el JSON raíz debe ser un objeto")
    return data


def _extract_client_config(payload: dict) -> dict:
    block = payload.get("installed") or payload.get("web") or payload
    if not isinstance(block, dict):
        raise ValueError("estructura de credenciales no reconocida")
    client_id = str(block.get("client_id") or "").strip()
    client_secret = str(block.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        raise ValueError("faltan 'client_id' o 'client_secret'")
    return {"client_id": client_id, "client_secret": client_secret}


def read_client_secret_file(path: Path | str) -> dict:
    """Lee y valida un JSON de credenciales OAuth de Google."""
    try:
        payload = _read_json(Path(path))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"No se pudo leer el archivo de credenciales: {exc}") from exc
    try:
        cfg = _extract_client_config(payload)
    except ValueError as exc:
        raise ValueError(
            "El archivo no parece un JSON de cliente OAuth de Google válido "
            f"({exc}). Descárgalo de Google Cloud → Credenciales → ID de cliente OAuth."
        ) from exc
    cfg["source"] = str(path)
    return cfg


def import_client_config(src: Path | str, base: Path | str | None = None) -> Path:
    """Valida el JSON elegido y lo copia como `youtube_client_secret.json` local."""
    source = Path(src).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"No existe el archivo: {source}")
    read_client_secret_file(source)
    dest = client_secret_path(base)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != dest.resolve():
        dest.write_bytes(source.read_bytes())
    return dest


def load_client_config(base: Path | str | None = None) -> dict | None:
    """Devuelve la configuración OAuth (desde .env o JSON local) o None."""
    base_path = _base(base)
    env_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip()
    env_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    if env_id and env_secret:
        return {"client_id": env_id, "client_secret": env_secret, "source": ".env"}

    path: Path | None = None
    candidate = client_secret_path(base_path)
    if candidate.is_file():
        path = candidate
    else:
        env_path = (os.environ.get("YOUTUBE_CLIENT_SECRETS") or "").strip()
        if env_path:
            extra = Path(env_path).expanduser()
            if not extra.is_absolute():
                extra = base_path / extra
            if extra.is_file():
                path = extra
    if path is None:
        return None
    try:
        cfg = read_client_secret_file(path)
    except ValueError:
        return None
    return cfg


# ------------------------------------------------------------------------ tokens
def load_token(base: Path | str | None = None) -> dict | None:
    path = token_path(base)
    if not path.is_file():
        return None
    try:
        data = _read_json(path)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def _save_token(tokens: dict, base: Path | str | None = None) -> Path:
    path = token_path(base)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(tokens, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def clear_token(base: Path | str | None = None) -> None:
    token_path(base).unlink(missing_ok=True)


def is_connected(base: Path | str | None = None) -> bool:
    tokens = load_token(base)
    if not tokens:
        return False
    if tokens.get("refresh_token"):
        return True
    try:
        expires_at = float(tokens.get("expires_at") or 0)
    except (TypeError, ValueError):
        return False
    return bool(tokens.get("access_token")) and time.time() < expires_at


def connection_status(base: Path | str | None = None) -> dict:
    """Estado para mostrar en la interfaz (sin exponer secretos)."""
    return {
        "configured": load_client_config(base) is not None,
        "connected": is_connected(base),
    }


# ------------------------------------------------------------------ errores API
def _extract_error(response) -> tuple[str | None, str]:
    """Extrae (reason, message) de una respuesta de error de Google."""
    try:
        payload = response.json()
    except ValueError:
        return None, str(getattr(response, "text", "") or "")[:300]
    if not isinstance(payload, dict):
        return None, str(payload)[:300]
    err = payload.get("error")
    if isinstance(err, dict):
        message = str(err.get("message") or "")
        errors = err.get("errors")
        reason = None
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            reason = errors[0].get("reason")
        if not reason:
            reason = err.get("status")
        return (str(reason) if reason else None), message
    if isinstance(err, str):
        message = str(payload.get("error_description") or payload.get("error_message") or err)
        return err, message
    return None, str(payload.get("message") or "")[:300]


def _friendly_error(reason: str | None, message: str, status: int | None = None) -> str:
    key = (reason or "").strip()
    low = f"{key} {message}".lower()
    status_part = f" [HTTP {status}]" if status else ""
    if key == "access_denied":
        return "Autorización cancelada en la ventana de Google."
    if key == "invalid_grant":
        return (
            "La autorización de YouTube ya no es válida (caducada o revocada). "
            "Vuelve a pulsar «Conectar cuenta»."
        )
    if key == "invalid_client" or "client_secret" in low and "invalid" in low:
        return "Las credenciales de cliente OAuth de Google no son válidas. Revisa el JSON o el .env."
    if key == "redirect_uri_mismatch":
        return (
            "El cliente OAuth no es de tipo «Aplicación de escritorio». "
            "Crea uno con ese tipo en Google Cloud y descarga de nuevo el JSON."
        )
    if "accessnotconfigured" in low or "youtube data api" in low:
        return (
            "La API «YouTube Data API v3» no está habilitada en tu proyecto de Google Cloud. "
            "Actívala en APIs y servicios → Biblioteca."
        )
    if key in ("quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded") or "quota" in low:
        return (
            "Se alcanzó el límite diario de subidas de YouTube para este proyecto. "
            "Inténtalo de nuevo mañana o sube el vídeo manualmente desde YouTube Studio."
        )
    if key == "youtubeSignupRequired":
        return (
            "La cuenta de Google no tiene un canal de YouTube. Crea un canal en YouTube "
            "y vuelve a conectar la cuenta."
        )
    detail = message.strip() or key or "error desconocido"
    if len(detail) > 280:
        detail = detail[:280] + "…"
    return f"YouTube rechazó la operación{status_part}: {detail}"


def _http_error(response, *, default: str | None = None) -> YouTubeError:
    reason, message = _extract_error(response)
    text = _friendly_error(reason, message, getattr(response, "status_code", None))
    if default and reason is None and not message:
        text = default
    return YouTubeError(text, code=reason or f"http_{getattr(response, 'status_code', '?')}")


# ------------------------------------------------------------------- OAuth flujo
def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_auth_url(cfg: dict, redirect_uri: str, state: str, code_challenge: str) -> str:
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return AUTH_URI + "?" + urllib.parse.urlencode(params)


_SUCCESS_HTML = (
    "<!doctype html><html lang='es'><head><meta charset='utf-8'><title>VIDEOFACTORY</title></head>"
    "<body style='font-family:Segoe UI,Arial,sans-serif;padding:40px;background:#0f172a;color:#e2e8f0'>"
    "<h2>Autorización recibida</h2><p>Ya puedes cerrar esta pestaña y volver a VIDEOFACTORY.</p></body></html>"
)
_FAIL_HTML = (
    "<!doctype html><html lang='es'><head><meta charset='utf-8'><title>VIDEOFACTORY</title></head>"
    "<body style='font-family:Segoe UI,Arial,sans-serif;padding:40px;background:#0f172a;color:#e2e8f0'>"
    "<h2>No se pudo autorizar</h2><p>Vuelve a VIDEOFACTORY para ver el detalle.</p></body></html>"
)


def run_oauth_flow(
    base: Path | str | None = None,
    *,
    open_browser: bool = True,
    status_cb: Callable[[str], None] | None = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict:
    """Abre el navegador, espera el callback local y guarda el token OAuth."""
    cfg = load_client_config(base)
    if cfg is None:
        raise YouTubeAuthError(
            "Falta el archivo de credenciales de Google (youtube_client_secret.json). "
            "Consulta la sección «Subir a YouTube» de la Ayuda.",
            code="not_configured",
        )

    def notify(text: str) -> None:
        if status_cb is not None:
            try:
                status_cb(text)
            except Exception:  # noqa: BLE001
                pass

    captured: dict[str, str] = {}
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # noqa: A002 - silenciar logs
            return

        def _reply(self, status: int, html: str) -> None:
            body = html.encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            if "code" not in params and "error" not in params:
                self._reply(404, _FAIL_HTML)
                return
            if not captured:
                captured.update({k: v[0] for k, v in params.items() if v})
                done.set()
            ok = "code" in params
            self._reply(200 if ok else 400, _SUCCESS_HTML if ok else _FAIL_HTML)

    try:
        server = HTTPServer(("127.0.0.1", 0), Handler)
    except OSError as exc:
        raise YouTubeAuthError(
            "No se pudo abrir el puerto local para recibir la autorización de Google. "
            f"Detalle: {exc}"
        ) from exc
    server.timeout = 0.5
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/"
    state = secrets.token_urlsafe(24)
    verifier, challenge = _pkce_pair()
    auth_url = build_auth_url(cfg, redirect_uri, state, challenge)

    def serve() -> None:
        deadline = time.time() + timeout + 2
        try:
            while not done.is_set() and time.time() < deadline:
                server.handle_request()
        finally:
            try:
                server.server_close()
            except OSError:
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        notify("Abriendo el navegador para autorizar la cuenta de YouTube…")
        opened = False
        if open_browser:
            try:
                opened = bool(webbrowser.open(auth_url))
            except Exception:  # noqa: BLE001
                opened = False
        if not opened:
            raise YouTubeAuthError(
                "No se pudo abrir el navegador automáticamente. Ábrelo y visita esta dirección "
                f"para autorizar la cuenta:\n\n{auth_url}"
            )
        notify("Esperando a que completes la autorización en el navegador…")
        if not done.wait(timeout):
            raise YouTubeAuthError(
                "Se agotó el tiempo de espera (5 minutos) sin completar la autorización. "
                "Vuelve a intentarlo cuando puedas iniciar sesión en el navegador.",
                code="timeout",
            )
    finally:
        try:
            server.server_close()
        except OSError:
            pass

    if captured.get("error"):
        raise YouTubeAuthError(_friendly_error(captured.get("error"), ""), code=captured.get("error"))
    if captured.get("state") != state:
        raise YouTubeAuthError("La respuesta de autorización no coincide con la solicitud (state). Vuelve a intentarlo.")
    code = captured.get("code")
    if not code:
        raise YouTubeAuthError("Google no devolvió un código de autorización.")

    notify("Intercambiando el código por un token de acceso…")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
    }
    try:
        response = requests.post(TOKEN_URI, data=data, timeout=30)
    except requests.RequestException as exc:
        raise YouTubeError("No se pudo conectar con Google para obtener el token. Revisa tu conexión.") from exc
    if response.status_code != 200:
        raise _http_error(response, default="Google rechazó el intercambio del código de autorización.")
    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise YouTubeAuthError("Google no devolvió un token de acceso válido. Vuelve a intentarlo.")
    now = time.time()
    existing = load_token(base) or {}
    refresh_token = payload.get("refresh_token") or existing.get("refresh_token")
    tokens = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": now + float(payload.get("expires_in") or 3600) - 30,
        "obtained_at": now,
        "scope": payload.get("scope") or SCOPE,
        "token_type": payload.get("token_type") or "Bearer",
    }
    _save_token(tokens, base)
    notify("Cuenta de YouTube conectada correctamente.")
    return {"connected": True, "has_refresh_token": bool(refresh_token), "expires_at": tokens["expires_at"]}


def get_access_token(base: Path | str | None = None, *, force_refresh: bool = False) -> str:
    """Token de acceso válido; lo renueva con el refresh_token si hace falta."""
    cfg = load_client_config(base)
    tokens = load_token(base)
    if tokens is None:
        raise YouTubeAuthError(
            "No hay ninguna cuenta de YouTube conectada. Pulsa «Conectar cuenta» en Opciones → YouTube.",
            code="not_connected",
        )
    now = time.time()
    if not force_refresh:
        try:
            expires_at = float(tokens.get("expires_at") or 0)
        except (TypeError, ValueError):
            expires_at = 0
        if tokens.get("access_token") and expires_at > now + 30:
            return str(tokens["access_token"])
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        raise YouTubeAuthError(
            "La conexión con YouTube caducó y no se puede renovar. Vuelve a conectar la cuenta.",
            code="reauth",
        )
    if cfg is None:
        raise YouTubeAuthError(
            "Falta el archivo de credenciales de Google para renovar la conexión con YouTube.",
            code="not_configured",
        )
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
    }
    try:
        response = requests.post(TOKEN_URI, data=data, timeout=30)
    except requests.RequestException as exc:
        raise YouTubeError("No se pudo conectar con Google para renovar el token. Revisa tu conexión.") from exc
    if response.status_code != 200:
        reason, message = _extract_error(response)
        raise YouTubeAuthError(_friendly_error(reason, message, response.status_code), code=reason or "token_error")
    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise YouTubeAuthError("Google no devolvió un token de acceso al renovarlo. Vuelve a conectar la cuenta.")
    tokens["access_token"] = access_token
    tokens["expires_at"] = now + float(payload.get("expires_in") or 3600) - 30
    tokens["obtained_at"] = now
    tokens["scope"] = payload.get("scope") or tokens.get("scope") or SCOPE
    tokens["token_type"] = payload.get("token_type") or tokens.get("token_type") or "Bearer"
    if payload.get("refresh_token"):
        tokens["refresh_token"] = payload["refresh_token"]
    _save_token(tokens, base)
    return str(access_token)


# ---------------------------------------------------------------------- subida
def _fit_tags(tags: list[str], limit: int = 500) -> list[str]:
    fitted: list[str] = []
    length = 0
    for tag in tags:
        tag = " ".join(str(tag or "").replace(",", " ").split()).strip("#").strip()
        if not tag:
            continue
        extra = len(tag) + (2 if fitted else 0)
        if length + extra > limit:
            continue
        fitted.append(tag)
        length += extra
    return fitted


def upload_video(
    video_path: Path | str,
    meta: dict | None = None,
    *,
    privacy: str = "private",
    base: Path | str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    category_id: str | None = None,
) -> dict:
    """Sube el MP4 a YouTube y devuelve sus identificadores. Lanza YouTubeError si falla."""
    video = Path(video_path)
    if not video.is_file():
        raise YouTubeUploadError(f"No se encontró el vídeo: {video}")
    if privacy not in VALID_PRIVACY:
        raise YouTubeUploadError("Privacidad no válida (usa private, unlisted o public).")
    meta = dict(meta or {})
    title = " ".join(str(meta.get("title") or video.stem).split())[:100] or video.stem
    description = str(meta.get("description") or "").replace("\r\n", "\n").strip()[:4900]
    raw_tags = meta.get("tags")
    if isinstance(raw_tags, str):
        raw_tags = [raw_tags]
    tags = _fit_tags(list(raw_tags)) if isinstance(raw_tags, (list, tuple)) else []
    made_for_kids = bool(meta.get("made_for_kids", False))
    category = str(category_id or meta.get("category_id") or "22").strip() or "22"
    language = str(meta.get("language") or "").strip()

    snippet: dict = {"title": title, "categoryId": category}
    if description:
        snippet["description"] = description
    if tags:
        snippet["tags"] = tags
    if language and _LANG_RE.match(language):
        snippet["defaultLanguage"] = language
        snippet["defaultAudioLanguage"] = language
    body = {
        "snippet": snippet,
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": made_for_kids},
    }

    size = video.stat().st_size
    if size <= 0:
        raise YouTubeUploadError("El archivo de vídeo está vacío.")

    def start_session(token: str):
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(size),
            "X-Upload-Content-Type": "video/mp4",
        }
        try:
            response = requests.post(
                UPLOAD_URI + "?uploadType=resumable&part=snippet,status",
                headers=headers,
                json=body,
                timeout=60,
            )
        except requests.RequestException as exc:
            raise YouTubeError("No se pudo conectar con YouTube. Revisa tu conexión a internet.") from exc
        if response.status_code in (200, 201):
            session_uri = response.headers.get("Location") or response.headers.get("location")
            if not session_uri:
                raise YouTubeUploadError("YouTube no devolvió la sesión de subida (cabecera Location).")
            return session_uri, response
        return None, response

    token = get_access_token(base)
    session_url, response = start_session(token)
    if session_url is None:
        if response.status_code == 401:
            token = get_access_token(base, force_refresh=True)
            session_url, response = start_session(token)
        if session_url is None:
            raise _http_error(response, default="YouTube rechazó el inicio de la subida.")

    report = progress_cb or (lambda uploaded, total: None)
    report(0, size)

    offset = 0
    stalls = 0
    result: dict | None = None
    last_response = None
    last_status: int | None = None
    with video.open("rb") as handle:
        while offset < size:
            handle.seek(offset)
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                raise YouTubeUploadError("El archivo cambió durante la subida.")
            end = offset + len(chunk) - 1
            last_status = None
            last_response = None
            for attempt in range(4):
                headers = {
                    "Authorization": f"Bearer {token}",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{size}",
                    "Content-Type": "video/mp4",
                }
                try:
                    last_response = requests.put(session_url, headers=headers, data=chunk, timeout=180)
                except requests.RequestException as exc:
                    if attempt < 3:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    raise YouTubeError(
                        "Se interrumpió la subida por un problema de red. Comprueba la conexión y vuelve a intentarlo."
                    ) from exc
                last_status = last_response.status_code
                if last_status in (200, 201):
                    result = last_response.json()
                    break
                if last_status == 308:
                    break
                if last_status == 401 and attempt == 0:
                    token = get_access_token(base, force_refresh=True)
                    continue
                if last_status in (500, 502, 503, 504) and attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise _http_error(last_response, default="YouTube rechazó un fragmento de la subida.")
            if result is not None:
                report(size, size)
                break

            new_offset = offset
            if last_status == 308 and last_response is not None:
                rng = last_response.headers.get("Range") or last_response.headers.get("range")
                if isinstance(rng, str) and "-" in rng:
                    try:
                        new_offset = int(rng.rsplit("-", 1)[1]) + 1
                    except ValueError:
                        new_offset = offset
            if new_offset <= offset:
                stalls += 1
                if stalls >= 3:
                    raise YouTubeUploadError(
                        "YouTube no confirmó el progreso de la subida. Inténtalo de nuevo en unos minutos."
                    )
            else:
                stalls = 0
                offset = min(new_offset, size)
                report(offset, size)

    if result is None:
        raise YouTubeUploadError("La subida terminó sin confirmación de YouTube. Revisa tu canal antes de reintentar.")
    video_id = result.get("id")
    if not video_id:
        raise YouTubeUploadError("YouTube no devolvió el identificador del vídeo subido.")
    status = result.get("status") if isinstance(result.get("status"), dict) else {}
    return {
        "video_id": str(video_id),
        "url": f"https://youtu.be/{video_id}",
        "watch_url": f"https://www.youtube.com/watch?v={video_id}",
        "privacy_status": str(status.get("privacyStatus") or privacy),
        "title": str((result.get("snippet") or {}).get("title") or title),
        "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def record_upload(out_dir: Path | str, result: dict) -> dict:
    """Guarda en youtube.json / youtube.txt el enlace del vídeo subido."""
    out = Path(out_dir)
    json_path = out / "youtube.json"
    meta: dict = {}
    if json_path.is_file():
        try:
            loaded = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except Exception:  # noqa: BLE001
            meta = {}
    meta.update({
        "youtube_video_id": result.get("video_id"),
        "youtube_url": result.get("url"),
        "youtube_watch_url": result.get("watch_url"),
        "privacy_status": result.get("privacy_status"),
        "uploaded_at": result.get("uploaded_at"),
    })
    json_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    txt_path = out / "youtube.txt"
    url = result.get("url")
    if txt_path.is_file() and url:
        txt = txt_path.read_text(encoding="utf-8")
        marker = "ENLACE YOUTUBE"
        if url not in txt:
            if marker in txt:
                txt = txt.split(marker)[0].rstrip() + "\n"
            txt = txt.rstrip() + f"\n\n{marker}\n{url}\n"
            txt_path.write_text(txt, encoding="utf-8")
    return meta


# ------------------------------------------------------------------------ CLI
def _find_target(target: Path) -> tuple[Path, Path, dict]:
    """Acepta un MP4, una carpeta output/<slug> o un guion de input_scripts."""
    target = Path(target).expanduser()
    if target.is_file() and target.suffix.lower() == ".mp4":
        video = target
        out_dir = target.parent
    elif target.is_file() and target.suffix.lower() == ".json":
        data = json.loads(target.read_text(encoding="utf-8-sig"))
        slug = str(data.get("slug") or target.stem)
        out_dir = ensure_user_data() / "output" / slug
        video = out_dir / f"{slug}.mp4"
    else:
        out_dir = target if target.is_dir() else ensure_user_data() / "output" / target.name
        videos = sorted(out_dir.glob("*.mp4")) if out_dir.is_dir() else []
        if not videos:
            raise FileNotFoundError(f"No se encontró ningún MP4 en {out_dir}")
        video = videos[0]
    if not video.is_file():
        raise FileNotFoundError(f"No se encontró el vídeo: {video}")
    meta = {}
    meta_path = out_dir / "youtube.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return video, out_dir, meta


def _cli(argv: list[str] | None = None) -> int:
    base = ensure_user_data()
    parser = argparse.ArgumentParser(description="Conexión y subida de vídeos a YouTube")
    parser.add_argument("target", nargs="?", help="MP4, carpeta output/<slug> o guion .json")
    parser.add_argument("--status", action="store_true", help="Mostrar estado de la conexión")
    parser.add_argument("--connect", action="store_true", help="Conectar la cuenta de YouTube (abre el navegador)")
    parser.add_argument("--disconnect", action="store_true", help="Borrar el token local de YouTube")
    parser.add_argument(
        "--privacy", choices=VALID_PRIVACY, default="private",
        help="Privacidad del vídeo subido (por defecto: private)",
    )
    parser.add_argument(
        "--client-secret", help="Ruta del JSON de credenciales OAuth de Google para importarlo",
    )
    args = parser.parse_args(argv)

    if args.client_secret:
        try:
            dest = import_client_config(args.client_secret, base)
            print(f"Credenciales guardadas en: {dest}")
        except (ValueError, FileNotFoundError, OSError) as exc:
            print(f"[error] {exc}", file=sys.stderr)
            return 1

    if args.disconnect:
        clear_token(base)
        print("Cuenta de YouTube desconectada (token local eliminado).")

    if args.status or (not args.connect and not args.target and not args.client_secret and not args.disconnect):
        status = connection_status(base)
        print(f"Credenciales de Google configuradas: {'sí' if status['configured'] else 'no'}")
        print(f"Cuenta de YouTube conectada: {'sí' if status['connected'] else 'no'}")
        if not status["configured"]:
            print(
                "Falta youtube_client_secret.json junto a la app (o YOUTUBE_CLIENT_ID / "
                "YOUTUBE_CLIENT_SECRET en .env). Consulta la Ayuda de la app."
            )
        if not args.connect and not args.target:
            return 0

    if args.connect:
        try:
            run_oauth_flow(base, status_cb=lambda text: print(f"  {text}"))
            print("Cuenta de YouTube conectada correctamente.")
        except YouTubeError as exc:
            print(f"[error] {exc}", file=sys.stderr)
            return 1
        if not args.target:
            return 0

    if args.target:
        try:
            video, out_dir, meta = _find_target(Path(args.target) if isinstance(args.target, str) else args.target)
        except Exception as exc:  # noqa: BLE001
            print(f"[error] {exc}", file=sys.stderr)
            return 1
        last_reported = [-1]

        def progress(uploaded: int, total: int) -> None:
            pct = int(uploaded * 100 / total) if total else 100
            if pct >= last_reported[0] + 20 or pct == 100:
                last_reported[0] = pct
                print(f"  Subiendo a YouTube… {pct}%")

        print(f"Subiendo «{meta.get('title') or video.name}» ({video.stat().st_size / (1024 * 1024):.1f} MB)…")
        try:
            result = upload_video(video, meta, privacy=args.privacy, base=base, progress_cb=progress)
            record_upload(out_dir, result)
        except YouTubeError as exc:
            print(f"[error] {exc}", file=sys.stderr)
            return 1
        print(f"Vídeo subido: {result['url']} (privacidad: {result['privacy_status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
