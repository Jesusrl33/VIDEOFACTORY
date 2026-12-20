"""Pruebas unitarias de la Fase 2: ASS, audio, TTS robusto y validación."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import main
import tts_provider
import validation


class TestAssSubtitles(unittest.TestCase):
    def test_format_ass_time(self):
        self.assertEqual(main.format_ass_time(0), "0:00:00.00")
        self.assertEqual(main.format_ass_time(1.234), "0:00:01.23")
        self.assertEqual(main.format_ass_time(3661.5), "1:01:01.50")

    def test_layout_vertical_and_horizontal(self):
        vertical = main.build_subtitle_layout(1080, 1920)
        self.assertTrue(vertical["is_vertical"])
        self.assertEqual(vertical["font_size"], 56)
        self.assertEqual(vertical["max_chars"], 28)
        self.assertEqual(vertical["max_lines"], 3)
        self.assertGreaterEqual(vertical["margin_v"], 0.2 * 1920)
        self.assertLessEqual(vertical["font_size"] * 0.56 * vertical["max_chars"], 1080 - 2 * vertical["margin_h"])

        horizontal = main.build_subtitle_layout(1920, 1080)
        self.assertFalse(horizontal["is_vertical"])
        self.assertEqual(horizontal["font_size"], 56)
        self.assertEqual(horizontal["max_chars"], 46)
        self.assertEqual(horizontal["max_lines"], 2)
        self.assertLess(horizontal["margin_v"], 0.1 * 1080)

    def test_split_phrase_for_cues_limits(self):
        text = (
            "Hoy, cuando llegue el miedo, respira hondo y repite con calma: "
            "«Tú eres mi refugio». No caminas solo."
        )
        pages = main.split_phrase_for_cues(text, max_chars=28, max_lines=3)
        self.assertGreaterEqual(len(pages), 2)
        for page in pages:
            lines = page.split("\n")
            self.assertLessEqual(len(lines), 3)
            for line in lines:
                self.assertLessEqual(len(line), 28)

    def test_short_phrase_is_single_cue(self):
        layout = main.build_subtitle_layout(1080, 1920)
        cues = main.make_phrase_cues("No caminas solo.", 59.977, 61.993, layout)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0]["text"], "No caminas solo.")
        self.assertAlmostEqual(cues[0]["start"], 59.977, places=3)
        self.assertAlmostEqual(cues[0]["end"], 61.993, places=3)

    def test_long_phrase_splits_contiguously(self):
        layout = main.build_subtitle_layout(1080, 1920)
        phrase = (
            "Hoy, cuando llegue el miedo, respira hondo y repite con calma: "
            "«Tú eres mi refugio». No caminas solo."
        )
        cues = main.make_phrase_cues(phrase, 10.0, 16.0, layout)
        self.assertGreaterEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0]["start"], 10.0, places=3)
        self.assertAlmostEqual(cues[-1]["end"], 16.0, places=3)
        for prev, cur in zip(cues, cues[1:]):
            self.assertAlmostEqual(prev["end"], cur["start"], places=3)
        for cue in cues:
            self.assertGreater(cue["end"], cue["start"])
            self.assertLessEqual(len(cue["text"].split("\n")), layout["max_lines"])

    def test_write_subtitles_ass_and_srt(self):
        layout = main.build_subtitle_layout(1080, 1920)
        cues = [
            {"start": 0.0, "end": 1.5, "text": "Hola {mundo}\nsegunda línea"},
            {"start": 1.5, "end": 3.0, "text": "Adiós."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            srt_path, ass_path = main.write_subtitles(out, cues, layout)
            srt = srt_path.read_text(encoding="utf-8")
            ass = ass_path.read_text(encoding="utf-8")
        self.assertIn("00:00:00,000 --> 00:00:01,500", srt)
        self.assertIn("Hola {mundo}\nsegunda línea", srt)
        self.assertIn("PlayResX: 1080", ass)
        self.assertIn("PlayResY: 1920", ass)
        self.assertIn("Style: Default,Georgia,56,", ass)
        self.assertIn("Dialogue: 0,0:00:00.00,0:00:01.50,Default,,0,0,0,,Hola (mundo)\\Nsegunda línea", ass)
        self.assertIn("Dialogue: 0,0:00:01.50,0:00:03.00,Default,,0,0,0,,Adiós.", ass)
        self.assertNotIn("{mundo}", ass)


class TestLoudnormParsing(unittest.TestCase):
    SAMPLE = (
        "[Parsed_loudnorm_1 @ 0000] \n{\n"
        '\t"input_i" : "-18.52",\n\t"input_tp" : "-3.10",\n'
        '\t"input_lra" : "4.80",\n\t"input_thresh" : "-28.60",\n'
        '\t"output_i" : "-16.00",\n\t"output_tp" : "-1.50",\n'
        '\t"target_offset" : "0.25"\n}\n'
    )

    def test_parse_ok(self):
        stats = main._parse_loudnorm_stats("ruido\n" + self.SAMPLE)
        self.assertIsNotNone(stats)
        self.assertEqual(stats["input_i"], "-18.52")
        self.assertEqual(stats["target_offset"], "0.25")

    def test_parse_invalid(self):
        self.assertIsNone(main._parse_loudnorm_stats("sin json"))
        self.assertIsNone(main._parse_loudnorm_stats('{"input_i": "nan"}'))


class TestValidationPhase2(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "profiles").mkdir()
        images = self.root / "assets" / "demo" / "images"
        images.mkdir(parents=True)
        (images / "a.jpg").write_bytes(b"jpg")
        self.profile = {
            "tts_provider": "edge",
            "voice": "es-CO-GonzaloNeural",
            "audio_eq": "bass=g=6:f=100:w=0.65",
        }
        self._write_profile()
        self.script = self.root / "scripts" / "demo.json"
        self.script.parent.mkdir()
        self.minimal = {
            "slug": "demo_video",
            "title": "Demo",
            "profile": "demo",
            "aspect_ratio": "16:9",
            "resolution": "1920x1080",
            "scenes": [
                {"id": 1, "narration": "Hola mundo.", "image_file": "a.jpg", "animation": "slow_zoom_in"},
            ],
        }

    def tearDown(self):
        self._tmp.cleanup()

    def _write_profile(self):
        (self.root / "profiles" / "demo.json").write_text(
            json.dumps(self.profile), encoding="utf-8"
        )

    def _check(self, data=None, allow_fallback=False):
        self.script.write_text(
            json.dumps(self.minimal if data is None else data, ensure_ascii=False),
            encoding="utf-8",
        )
        return validation.validate_script_file(
            self.script, self.root, allow_image_fallback=allow_fallback
        )

    def test_profile_fallback_valid(self):
        self.profile.update({"tts_provider": "elevenlabs", "tts_fallback": ["edge"], "tts_max_attempts": 2})
        self._write_profile()
        errors, _ = validation.validate_profile("demo", self.profile)
        self.assertEqual(errors, [])

    def test_profile_fallback_invalid(self):
        self.profile["tts_fallback"] = ["edge", "inventado"]
        self._write_profile()
        errors, _ = validation.validate_profile("demo", self.profile)
        self.assertTrue(any("tts_fallback" in e for e in errors), errors)

    def test_profile_loudness_and_attempts(self):
        self.profile.update({"loudness_lufs": -20, "true_peak_db": -1.0, "tts_max_attempts": 5})
        errors, _ = validation.validate_profile("demo", self.profile)
        self.assertEqual(errors, [])
        self.profile.update({"loudness_lufs": -5, "true_peak_db": 2, "tts_max_attempts": 9})
        errors, _ = validation.validate_profile("demo", self.profile)
        self.assertEqual(len(errors), 3, errors)

    def test_pauses_valid_and_invalid(self):
        data = json.loads(json.dumps(self.minimal))
        data["pause_between_phrases"] = 0.4
        data["pause_between_scenes"] = 1
        _, errors, _ = self._check(data)
        self.assertEqual(errors, [])
        data["pause_between_phrases"] = 8
        data["pause_between_scenes"] = "0.5"
        _, errors, _ = self._check(data)
        self.assertEqual(len(errors), 2, errors)

    def test_music_file_missing(self):
        data = json.loads(json.dumps(self.minimal))
        data["music_file"] = "assets/demo/music/no_existe.mp3"
        _, errors, _ = self._check(data)
        self.assertTrue(any("music_file" in e for e in errors), errors)

    def test_music_file_valid_and_options(self):
        music = self.root / "music.mp3"
        music.write_bytes(b"ID3")
        data = json.loads(json.dumps(self.minimal))
        data.update({
            "music_file": str(music),
            "music_volume_db": -18,
            "music_fade_in": 1.5,
            "music_fade_out": 2.0,
        })
        _, errors, _ = self._check(data)
        self.assertEqual(errors, [])
        data["music_volume_db"] = -80
        data["music_fade_in"] = 30
        _, errors, _ = self._check(data)
        self.assertEqual(len(errors), 2, errors)

    def test_resolve_music_path_absolute_and_none(self):
        music = self.root / "music.mp3"
        music.write_bytes(b"ID3")
        self.assertEqual(main.resolve_music_path({"music_file": str(music)}), music.resolve())
        self.assertIsNone(main.resolve_music_path({}))
        self.assertIsNone(main.resolve_music_path({"music_file": "   "}))


class TestTtsProviderErrors(unittest.TestCase):
    def test_elevenlabs_quota_exceeded_parse_and_redact(self):
        key = "sk_super_secreta_123"
        resp = httpx.Response(
            401,
            json={
                "detail": {
                    "status": "quota_exceeded",
                    "message": f"Your account has 0 credits left. key={key}",
                }
            },
        )
        code, message = tts_provider._parse_elevenlabs_error(resp, key)
        self.assertEqual(code, "quota_exceeded")
        self.assertIn("0 credits", message)
        self.assertNotIn(key, message)
        err = tts_provider._http_error("elevenlabs", resp, key, code, message)
        self.assertFalse(err.retriable)
        self.assertEqual(err.code, "quota_exceeded")
        self.assertIn("sin créditos", str(err))
        self.assertNotIn(key, str(err))

    def test_missing_permissions_and_missing_key(self):
        resp = httpx.Response(401, json={"detail": {"status": "missing_permissions", "message": "no user_read"}})
        code, message = tts_provider._parse_elevenlabs_error(resp, "sk_x")
        self.assertEqual(code, "missing_permissions")
        err = tts_provider._http_error("elevenlabs", resp, "sk_x", code, message)
        self.assertIn("permisos", str(err))

        with patch.dict("os.environ", {"ELEVENLABS_API_KEY": ""}, clear=False):
            with self.assertRaises(tts_provider.TTSProviderError) as ctx:
                import asyncio
                asyncio.run(tts_provider._synth_elevenlabs("hola", {}, Path("x.mp3")))
        self.assertEqual(ctx.exception.code, "missing_api_key")

    def test_retriable_http_errors(self):
        resp429 = httpx.Response(429, headers={"Retry-After": "2.5"}, json={"detail": {"status": "rate_limit_exceeded"}})
        err = tts_provider._http_error("elevenlabs", resp429, "k", "rate_limit_exceeded", "slow down")
        self.assertTrue(err.retriable)
        self.assertEqual(err.retry_after, 2.5)

        resp500 = httpx.Response(500, text="internal")
        code, message = tts_provider._parse_openai_error(resp500, "k")
        self.assertIsNone(code)
        self.assertEqual(message, "internal")
        err500 = tts_provider._http_error("openai", resp500, "k", code, message)
        self.assertTrue(err500.retriable)

    def test_provider_chain(self):
        self.assertEqual(tts_provider._provider_chain({"tts_provider": "edge"}), ["edge"])
        self.assertEqual(
            tts_provider._provider_chain({"tts_provider": "elevenlabs"}),
            ["elevenlabs", "edge"],
        )
        self.assertEqual(
            tts_provider._provider_chain({"tts_provider": "elevenlabs", "tts_fallback": []}),
            ["elevenlabs"],
        )
        self.assertEqual(
            tts_provider._provider_chain({"tts_provider": "openai", "tts_fallback": ["edge", "openai"]}),
            ["openai", "edge"],
        )
        with self.assertRaises(tts_provider.TTSProviderError):
            tts_provider._provider_chain({"tts_provider": "inventado"})
        with self.assertRaises(tts_provider.TTSProviderError):
            tts_provider._provider_chain({"tts_provider": "edge", "tts_fallback": ["otro"]})

    def test_cache_key_sensitivity(self):
        profile = {"voice": "v1", "rate": "-8%", "pitch": "-6Hz"}
        k1 = tts_provider._cache_key("edge", "Hola.", profile)
        self.assertEqual(k1, tts_provider._cache_key("edge", "Hola.", dict(profile)))
        self.assertNotEqual(k1, tts_provider._cache_key("edge", "Hola!", profile))
        self.assertNotEqual(k1, tts_provider._cache_key("edge", "Hola.", {**profile, "rate": "-4%"}))
        self.assertNotEqual(k1, tts_provider._cache_key("edge", "Hola.", {**profile, "voice": "v2"}))
        self.assertNotEqual(k1, tts_provider._cache_key("openai", "Hola.", profile))


class TestTtsAsyncBehaviour(unittest.IsolatedAsyncioTestCase):
    async def test_retries_then_success(self):
        calls = []

        async def fake_call(provider, text, profile, out_mp3):
            calls.append(provider)
            if len(calls) < 3:
                raise tts_provider.TTSProviderError(
                    provider, "fallo temporal", code="network_error", retriable=True, retry_after=0.01
                )
            out_mp3.write_bytes(b"ID3ok")

        profile = {"tts_provider": "edge", "tts_max_attempts": 3}
        with patch.object(tts_provider, "_call_provider", side_effect=fake_call), \
             patch.object(tts_provider.asyncio, "sleep", new=AsyncMock()) as sleep_mock:
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "a.mp3"
                await tts_provider._synth_with_retries("edge", "Hola.", profile, out)
                self.assertEqual(out.read_bytes(), b"ID3ok")
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep_mock.await_count, 2)

    async def test_non_retriable_does_not_retry(self):
        calls = []

        async def fake_call(provider, text, profile, out_mp3):
            calls.append(provider)
            raise tts_provider.TTSProviderError(provider, "cuota", code="quota_exceeded", retriable=False)

        with patch.object(tts_provider, "_call_provider", side_effect=fake_call), \
             patch.object(tts_provider.asyncio, "sleep", new=AsyncMock()) as sleep_mock:
            with self.assertRaises(tts_provider.TTSProviderError):
                await tts_provider._synth_with_retries("elevenlabs", "Hola.", {"tts_max_attempts": 3}, Path("x.mp3"))
        self.assertEqual(calls, ["elevenlabs"])
        sleep_mock.assert_not_awaited()

    async def test_fallback_disable_and_cache(self):
        calls = []

        async def fake_call(provider, text, profile, out_mp3):
            calls.append(provider)
            if provider == "elevenlabs":
                raise tts_provider.TTSProviderError(
                    "elevenlabs", "sin créditos [HTTP 401, quota_exceeded]", code="quota_exceeded"
                )
            out_mp3.write_bytes(b"ID3edge")

        profile = {
            "tts_provider": "elevenlabs",
            "tts_fallback": ["edge"],
            "voice": "v",
            "rate": "0%",
            "pitch": "0Hz",
            "tts_max_attempts": 2,
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cache_dir = tmp_path / "cache"
            with patch.object(tts_provider, "_call_provider", side_effect=fake_call), \
                 patch.object(tts_provider, "_probe_duration", return_value=1.0), \
                 patch.object(tts_provider.asyncio, "sleep", new=AsyncMock()) as sleep_mock:
                first = await tts_provider.synthesize_speech(
                    "Hola mundo.", profile, tmp_path / "a.mp3", cache_dir=cache_dir
                )
                self.assertEqual(first["provider"], "edge")
                self.assertEqual(first["fallback_from"], "elevenlabs")
                self.assertFalse(first["cached"])
                self.assertEqual(first["primary_error"], "elevenlabs: sin créditos [HTTP 401, quota_exceeded]")
                self.assertEqual(first["primary_detail"], "sin créditos [HTTP 401, quota_exceeded]")
                self.assertEqual(calls, ["elevenlabs", "edge"])
                sleep_mock.assert_not_awaited()  # el 401 de cuota no se reintenta
                self.assertTrue(any(cache_dir.glob("*.mp3")))

                disabled = {"elevenlabs": first["primary_detail"]}
                second = await tts_provider.synthesize_speech(
                    "Otra frase.", profile, tmp_path / "b.mp3",
                    cache_dir=cache_dir, disabled_providers=disabled,
                )
                self.assertEqual(second["provider"], "edge")
                self.assertEqual(second["fallback_from"], "elevenlabs")
                self.assertEqual(calls, ["elevenlabs", "edge", "edge"])

                third = await tts_provider.synthesize_speech(
                    "Hola mundo.", profile, tmp_path / "c.mp3",
                    cache_dir=cache_dir, disabled_providers=disabled,
                )
                self.assertTrue(third["cached"])
                self.assertEqual(third["provider"], "edge")
                self.assertEqual(calls, ["elevenlabs", "edge", "edge"])
                self.assertEqual((tmp_path / "c.mp3").read_bytes(), b"ID3edge")

    async def test_all_providers_fail_is_clear(self):
        key = "sk_no_debe_salir"

        async def fake_call(provider, text, profile, out_mp3):
            raise tts_provider.TTSProviderError(
                provider, f"sin créditos key={key} [HTTP 401, quota_exceeded]", code="quota_exceeded"
            )

        profile = {
            "tts_provider": "elevenlabs",
            "tts_fallback": ["edge"],
            "tts_max_attempts": 2,
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(tts_provider, "_call_provider", side_effect=fake_call), \
             patch.object(tts_provider.asyncio, "sleep", new=AsyncMock()):
            with self.assertRaises(tts_provider.TTSProviderError) as ctx:
                await tts_provider.synthesize_speech("Hola.", profile, Path(tmp) / "x.mp3")
        self.assertEqual(ctx.exception.code, "all_providers_failed")
        text = str(ctx.exception)
        self.assertIn("elevenlabs", text)
        self.assertIn("edge", text)
        self.assertIn("quota_exceeded", text)


if __name__ == "__main__":
    unittest.main()
