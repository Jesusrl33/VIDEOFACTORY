"""Pruebas de la Fase 4: subida a YouTube (sin red real), ayuda y neutralidad."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import help_text
import metadata
import validation
import youtube_uploader as yt

REPO = Path(__file__).resolve().parent.parent


def _write_client_json(path: Path, *, key: str = "installed") -> Path:
    path.write_text(
        json.dumps({
            key: {
                "client_id": "cid-123.apps.googleusercontent.com",
                "client_secret": "secret-xyz",
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        }),
        encoding="utf-8",
    )
    return path


class _FakeResponse:
    def __init__(self, status_code: int, payload=None, headers=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("sin JSON")
        return self._payload


class _BaseTmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name).resolve()
        self.env_patch = mock.patch.dict(os.environ, {}, clear=False)
        self.env_patch.start()
        for key in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_CLIENT_SECRETS"):
            os.environ.pop(key, None)

    def tearDown(self):
        self.env_patch.stop()
        self._tmp.cleanup()


class TestClientConfig(_BaseTmp):
    def test_read_valid_installed_and_bare(self):
        p1 = _write_client_json(self.base / "a.json")
        cfg = yt.read_client_secret_file(p1)
        self.assertEqual(cfg["client_id"], "cid-123.apps.googleusercontent.com")
        self.assertEqual(cfg["client_secret"], "secret-xyz")
        p2 = self.base / "b.json"
        p2.write_text(json.dumps({"client_id": "id", "client_secret": "sec"}), encoding="utf-8")
        self.assertEqual(yt.read_client_secret_file(p2)["client_secret"], "sec")

    def test_read_invalid_files(self):
        bad = self.base / "bad.json"
        bad.write_text("{no es json", encoding="utf-8")
        with self.assertRaises(ValueError):
            yt.read_client_secret_file(bad)
        empty = self.base / "empty.json"
        empty.write_text(json.dumps({"installed": {"client_id": ""}}), encoding="utf-8")
        with self.assertRaises(ValueError):
            yt.read_client_secret_file(empty)

    def test_import_copies_and_validates(self):
        src = _write_client_json(self.base / "descargado.json")
        dest = yt.import_client_config(src, self.base)
        self.assertEqual(dest, self.base / yt.CLIENT_SECRET_FILENAME)
        self.assertTrue(dest.is_file())
        self.assertEqual(dest.read_bytes(), src.read_bytes())
        bad = self.base / "malo.json"
        bad.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            yt.import_client_config(bad, self.base)
        with self.assertRaises(FileNotFoundError):
            yt.import_client_config(self.base / "no_existe.json", self.base)

    def test_load_client_config_sources(self):
        self.assertIsNone(yt.load_client_config(self.base))
        _write_client_json(self.base / yt.CLIENT_SECRET_FILENAME)
        self.assertEqual(yt.load_client_config(self.base)["client_secret"], "secret-xyz")
        with mock.patch.dict(os.environ, {
            "YOUTUBE_CLIENT_ID": "env-id", "YOUTUBE_CLIENT_SECRET": "env-secret",
        }):
            cfg = yt.load_client_config(self.base)
        self.assertEqual(cfg["client_id"], "env-id")
        self.assertEqual(cfg["source"], ".env")
        # Un JSON corrupto no rompe la carga: se trata como "no configurado".
        (self.base / yt.CLIENT_SECRET_FILENAME).write_text("roto", encoding="utf-8")
        self.assertIsNone(yt.load_client_config(self.base))

    def test_auth_url_params(self):
        url = yt.build_auth_url(
            {"client_id": "cid", "client_secret": "s"}, "http://127.0.0.1:5555/", "st", "ch"
        )
        self.assertTrue(url.startswith(yt.AUTH_URI + "?"))
        for part in ("access_type=offline", "prompt=consent", "code_challenge=ch", "state=st"):
            self.assertIn(part, url)
        self.assertIn("youtube.upload", url)


class TestTokens(_BaseTmp):
    def test_token_roundtrip_and_clear(self):
        self.assertFalse(yt.is_connected(self.base))
        self.assertEqual(yt.connection_status(self.base)["connected"], False)
        yt._save_token({"access_token": "a", "refresh_token": "r", "expires_at": 0}, self.base)
        self.assertTrue(yt.token_path(self.base).is_file())
        self.assertTrue(yt.is_connected(self.base))
        self.assertEqual(yt.connection_status(self.base)["connected"], True)
        yt.clear_token(self.base)
        self.assertFalse(yt.token_path(self.base).exists())
        self.assertFalse(yt.is_connected(self.base))

    def test_token_without_refresh_expires(self):
        yt._save_token({"access_token": "a", "expires_at": 1}, self.base)
        self.assertFalse(yt.is_connected(self.base))
        yt._save_token({"access_token": "a", "expires_at": 9999999999}, self.base)
        self.assertTrue(yt.is_connected(self.base))

    def test_oauth_without_config_raises(self):
        with self.assertRaises(yt.YouTubeAuthError) as ctx:
            yt.run_oauth_flow(self.base, open_browser=False)
        self.assertEqual(ctx.exception.code, "not_configured")

    def test_get_access_token_not_connected(self):
        with self.assertRaises(yt.YouTubeAuthError) as ctx:
            yt.get_access_token(self.base)
        self.assertEqual(ctx.exception.code, "not_connected")

    def test_get_access_token_refreshes(self):
        _write_client_json(self.base / yt.CLIENT_SECRET_FILENAME)
        yt._save_token(
            {"access_token": "viejo", "refresh_token": "ref", "expires_at": 1}, self.base
        )
        fake = _FakeResponse(200, {"access_token": "nuevo", "expires_in": 3600})
        with mock.patch.object(yt.requests, "post", return_value=fake) as post:
            token = yt.get_access_token(self.base)
        self.assertEqual(token, "nuevo")
        sent = post.call_args.kwargs["data"]
        self.assertEqual(sent["grant_type"], "refresh_token")
        self.assertEqual(sent["refresh_token"], "ref")
        self.assertEqual(yt.load_token(self.base)["refresh_token"], "ref")
        self.assertGreater(yt.load_token(self.base)["expires_at"], 1)
        # El token renovado se reutiliza sin volver a pedir uno.
        with mock.patch.object(yt.requests, "post") as post2:
            self.assertEqual(yt.get_access_token(self.base), "nuevo")
        post2.assert_not_called()

    def test_refresh_revoked_raises_auth_error(self):
        _write_client_json(self.base / yt.CLIENT_SECRET_FILENAME)
        yt._save_token(
            {"access_token": "viejo", "refresh_token": "ref", "expires_at": 1}, self.base
        )
        fake = _FakeResponse(400, {"error": "invalid_grant", "error_description": "Token revoked"})
        with mock.patch.object(yt.requests, "post", return_value=fake):
            with self.assertRaises(yt.YouTubeAuthError) as ctx:
                yt.get_access_token(self.base)
        self.assertIn("ya no es válida", str(ctx.exception))


class TestErrors(unittest.TestCase):
    def test_extract_error_forms(self):
        resp = _FakeResponse(403, {"error": {
            "message": "Quota exceeded", "errors": [{"reason": "quotaExceeded"}],
        }})
        reason, message = yt._extract_error(resp)
        self.assertEqual(reason, "quotaExceeded")
        self.assertEqual(message, "Quota exceeded")
        resp2 = _FakeResponse(400, {"error": "invalid_grant", "error_description": "Bad"})
        self.assertEqual(yt._extract_error(resp2)[0], "invalid_grant")
        resp3 = _FakeResponse(500, None, text="fallo interno")
        self.assertEqual(yt._extract_error(resp3)[1], "fallo interno")

    def test_friendly_messages(self):
        self.assertIn("cancelada", yt._friendly_error("access_denied", ""))
        self.assertIn("límite diario", yt._friendly_error("quotaExceeded", "", 403))
        self.assertIn("no está habilitada", yt._friendly_error("accessNotConfigured", ""))
        self.assertIn("no tiene un canal", yt._friendly_error("youtubeSignupRequired", ""))
        self.assertIn("Aplicación de escritorio", yt._friendly_error("redirect_uri_mismatch", ""))
        self.assertIn("YouTube rechazó", yt._friendly_error("badRequest", "Algo mal", 400))


class TestUpload(_BaseTmp):
    def _connected(self):
        _write_client_json(self.base / yt.CLIENT_SECRET_FILENAME)
        yt._save_token({"access_token": "tok", "refresh_token": "ref", "expires_at": 9999999999}, self.base)
        self.video = self.base / "video.mp4"
        self.video.write_bytes(b"0123456789" * 10)

    def test_upload_success(self):
        self._connected()
        start = _FakeResponse(200, {}, headers={"Location": "https://upload.example/session"})
        done = _FakeResponse(200, {
            "id": "VID123",
            "snippet": {"title": "Título de prueba"},
            "status": {"privacyStatus": "unlisted"},
        })
        progress = []
        meta = {
            "title": "Título de prueba",
            "description": "Descripción",
            "tags": ["cocina", "recetas"],
            "category_id": "26",
            "language": "es",
            "made_for_kids": False,
        }
        with mock.patch.object(yt.requests, "post", return_value=start) as post, \
                mock.patch.object(yt.requests, "put", return_value=done) as put:
            result = yt.upload_video(
                self.video, meta, privacy="unlisted", base=self.base,
                progress_cb=lambda u, t: progress.append((u, t)),
            )
        self.assertEqual(result["video_id"], "VID123")
        self.assertEqual(result["url"], "https://youtu.be/VID123")
        self.assertEqual(result["privacy_status"], "unlisted")
        self.assertIn("uploadType=resumable", post.call_args.args[0])
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["snippet"]["title"], "Título de prueba")
        self.assertEqual(body["snippet"]["categoryId"], "26")
        self.assertEqual(body["snippet"]["defaultLanguage"], "es")
        self.assertEqual(body["snippet"]["tags"], ["cocina", "recetas"])
        self.assertEqual(body["status"], {"privacyStatus": "unlisted", "selfDeclaredMadeForKids": False})
        self.assertEqual(post.call_args.kwargs["headers"]["X-Upload-Content-Length"], "100")
        put_headers = put.call_args.kwargs["headers"]
        self.assertEqual(put_headers["Content-Range"], "bytes 0-99/100")
        self.assertEqual(put_headers["Authorization"], "Bearer tok")
        self.assertEqual(progress, [(0, 100), (100, 100)])

    def test_upload_start_error_quota(self):
        self._connected()
        start = _FakeResponse(403, {"error": {
            "message": "The request cannot be completed because you have exceeded your quota.",
            "errors": [{"reason": "quotaExceeded"}],
        }})
        with mock.patch.object(yt.requests, "post", return_value=start):
            with self.assertRaises(yt.YouTubeError) as ctx:
                yt.upload_video(self.video, {"title": "x"}, base=self.base)
        self.assertIn("límite diario", str(ctx.exception))
        self.assertEqual(ctx.exception.code, "quotaExceeded")

    def test_upload_retries_after_401(self):
        self._connected()
        start_401 = _FakeResponse(401, {"error": {"message": "Unauthorized"}})
        good_start = _FakeResponse(200, {}, headers={"Location": "https://upload.example/session"})
        done = _FakeResponse(200, {"id": "V2", "status": {"privacyStatus": "private"}})
        yt._save_token({"access_token": "caducado", "refresh_token": "ref", "expires_at": 9999999999}, self.base)
        fresh = _FakeResponse(200, {"access_token": "tok2", "expires_in": 3600})
        # Flujo real: el primer POST falla con 401, se renueva el token y se reintenta.
        calls = {"n": 0}

        def fake_post(url, **kwargs):
            calls["n"] += 1
            if url == yt.TOKEN_URI:
                return fresh
            return start_401 if calls["n"] == 1 else good_start

        with mock.patch.object(yt.requests, "post", side_effect=fake_post), \
                mock.patch.object(yt.requests, "put", return_value=done):
            result = yt.upload_video(self.video, {"title": "x"}, base=self.base)
        self.assertEqual(result["video_id"], "V2")
        self.assertEqual(yt.load_token(self.base)["access_token"], "tok2")

    def test_upload_validation_errors(self):
        with self.assertRaises(yt.YouTubeUploadError):
            yt.upload_video(self.base / "no.mp4", {}, base=self.base)
        empty = self.base / "vacio.mp4"
        empty.write_bytes(b"")
        with self.assertRaises(yt.YouTubeUploadError):
            yt.upload_video(empty, {}, base=self.base)
        self._connected()
        with self.assertRaises(yt.YouTubeUploadError):
            yt.upload_video(self.video, {}, privacy="secreto", base=self.base)

    def test_fit_tags_limit(self):
        tags = yt._fit_tags(["cocina", "#recetas", "  ", "a" * 300, "b" * 300])
        self.assertEqual(tags[:2], ["cocina", "recetas"])
        self.assertLessEqual(sum(len(t) + 2 for t in tags), 500)

    def test_record_upload_updates_files(self):
        out = self.base / "output" / "demo"
        out.mkdir(parents=True)
        (out / "youtube.json").write_text(json.dumps({"title": "Demo", "kind": "long"}), encoding="utf-8")
        (out / "youtube.txt").write_text("TÍTULO\nDemo\n\nDESCRIPCIÓN\nHola\n", encoding="utf-8")
        result = {"video_id": "ID1", "url": "https://youtu.be/ID1", "watch_url": "https://www.youtube.com/watch?v=ID1",
                  "privacy_status": "private", "uploaded_at": "2026-12-18T10:00:00+00:00"}
        meta = yt.record_upload(out, result)
        self.assertEqual(meta["youtube_video_id"], "ID1")
        self.assertEqual(meta["title"], "Demo")
        saved = json.loads((out / "youtube.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["youtube_url"], "https://youtu.be/ID1")
        txt = (out / "youtube.txt").read_text(encoding="utf-8")
        self.assertIn("ENLACE YOUTUBE", txt)
        self.assertIn("https://youtu.be/ID1", txt)
        # Registrar dos veces no duplica el enlace.
        yt.record_upload(out, result)
        txt2 = (out / "youtube.txt").read_text(encoding="utf-8")
        self.assertEqual(txt2.count("https://youtu.be/ID1"), 1)

    def test_find_target(self):
        self._connected()
        video, out_dir, meta = yt._find_target(self.video)
        self.assertEqual(video, self.video)
        self.assertEqual(out_dir, self.base)
        self.assertEqual(meta, {})
        slug_dir = self.base / "output" / "demo"
        slug_dir.mkdir(parents=True)
        clip = slug_dir / "demo.mp4"
        clip.write_bytes(b"mp4")
        (slug_dir / "youtube.json").write_text(json.dumps({"title": "Demo"}), encoding="utf-8")
        video2, out2, meta2 = yt._find_target(slug_dir)
        self.assertEqual(video2, clip)
        self.assertEqual(meta2["title"], "Demo")
        with self.assertRaises(FileNotFoundError):
            yt._find_target(self.base / "output" / "inexistente")


class TestNeutralityAndHelp(unittest.TestCase):
    def test_generic_profile_is_valid_and_default(self):
        for name in ("generico.json", "religioso.json"):
            data = json.loads((REPO / "profiles" / name).read_text(encoding="utf-8-sig"))
            errors, _ = validation.validate_profile(name, data)
            self.assertEqual(errors, [], name)
        generico = json.loads((REPO / "profiles" / "generico.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(generico["tts_provider"], "edge")
        self.assertEqual(generico["youtube_category_id"], "22")
        self.assertNotIn("youtube_tags", generico)

    def test_generic_profile_metadata_is_neutral(self):
        generico = json.loads((REPO / "profiles" / "generico.json").read_text(encoding="utf-8-sig"))
        data = {
            "slug": "receta_rapida", "title": "Receta rápida de pasta", "profile": "generico",
            "mode": "long", "aspect_ratio": "16:9", "resolution": "1920x1080",
            "scenes": [{"narration": "Hoy preparamos una receta sencilla y rápida."}],
        }
        meta = metadata.build_youtube_metadata(
            data, slug="receta_rapida", width=1920, height=1080, duration=30,
            profile_name="generico", profile=generico,
        )
        blob = (meta["title"] + " " + meta["description"] + " " + meta["tags_string"]).lower()
        for word in ("oración", "oracion", "dios", "biblia", "cristian", "fe ", "salmo"):
            self.assertNotIn(word, blob)
        self.assertIn("suscríbete al canal", meta["description"].lower())

    def test_religious_profile_keeps_its_own_texts(self):
        religioso = json.loads((REPO / "profiles" / "religioso.json").read_text(encoding="utf-8-sig"))
        self.assertIn("#oracion", religioso["youtube_hashtags"])
        self.assertIn("oración", religioso["youtube_tags"])
        self.assertIn("🙏", religioso["youtube_excerpt_prefix"])
        self.assertIn("oraciones", religioso["youtube_cta"])

    def test_help_sections(self):
        headings = [h for h, _ in help_text.HELP_SECTIONS]
        self.assertEqual(len(headings), len(set(headings)))
        for required in ("Uso rápido", "Subir a YouTube", "Carpeta de vídeos y vista previa",
                         "Adaptarla a otra temática (esqueleto)"):
            self.assertIn(required, headings)
        plain = help_text.help_plain_text()
        self.assertIn("YouTube Data API v3", plain)
        self.assertIn("youtube_client_secret.json", plain)
        self.assertIn("Aplicación de escritorio", plain)

    def test_help_mentions_youtube_but_app_is_neutral(self):
        # La interfaz principal no debe tener textos religiosos por defecto.
        gui_src = (REPO / "gui_app.py").read_text(encoding="utf-8")
        for term in ("oración", "meditación", "Creador de vídeos de fe", "oraciones"):
            self.assertNotIn(term, gui_src, term)
        help_src = (REPO / "help_text.py").read_text(encoding="utf-8")
        self.assertNotIn("Creador de vídeos de oración", help_src)
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("Creador de vídeos de oración", readme)

    def test_validation_new_profile_fields(self):
        errors, _ = validation.validate_profile("x", {"youtube_hashtags": ["#a", " "]})
        self.assertTrue(any("youtube_hashtags" in e for e in errors))
        errors, _ = validation.validate_profile("x", {"youtube_hashtags": "#a"})
        self.assertEqual(errors, [])
        errors, _ = validation.validate_profile("x", {"display_name": "  "})
        self.assertTrue(any("display_name" in e for e in errors))
        errors, _ = validation.validate_profile("x", {"youtube_cta": 5})
        self.assertTrue(any("youtube_cta" in e for e in errors))
        errors, _ = validation.validate_profile("x", {"youtube_excerpt_prefix": ["no"]})
        self.assertTrue(any("youtube_excerpt_prefix" in e for e in errors))
        errors, _ = validation.validate_profile("x", {"youtube_category_id": "abc"})
        self.assertTrue(any("youtube_category_id" in e for e in errors))
        errors, _ = validation.validate_profile("x", {"youtube_category_id": "27"})
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
