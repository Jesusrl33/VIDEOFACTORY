"""Pruebas unitarias rápidas (stdlib unittest) de la Fase 0 + Fase 1."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import main
import validation


class TestSubtitleHelpers(unittest.TestCase):
    def test_format_srt_time(self):
        self.assertEqual(main.format_srt_time(0), "00:00:00,000")
        self.assertEqual(main.format_srt_time(3661.5), "01:01:01,500")
        self.assertEqual(main.format_srt_time(3.6484), "00:00:03,648")

    def test_split_into_phrases(self):
        text = "La Biblia dice: «Venid a mí». Descanso. ¿Listo? Sí…"
        self.assertEqual(
            main.split_into_phrases(text),
            ["La Biblia dice: «Venid a mí».", "Descanso.", "¿Listo?", "Sí…"],
        )

    def test_split_into_phrases_empty(self):
        self.assertEqual(main.split_into_phrases("   "), [])

    def test_wrap_subtitle_lines(self):
        wrapped = main.wrap_subtitle_lines("Respira hondo por la nariz, despacio.", max_chars=20)
        self.assertEqual(wrapped, "Respira hondo por la\nnariz, despacio.")
        self.assertTrue(all(len(line) <= 20 for line in wrapped.splitlines()))


class TestResolutionAndSlug(unittest.TestCase):
    def test_parse_resolution(self):
        self.assertEqual(validation.parse_resolution("1920x1080"), (1920, 1080))
        self.assertEqual(validation.parse_resolution("1080X1920"), (1080, 1920))
        self.assertIsNone(validation.parse_resolution("1920*1080"))
        self.assertIsNone(validation.parse_resolution("0x1080"))
        self.assertIsNone(validation.parse_resolution(1080))

    def test_resolve_target_resolution(self):
        self.assertEqual(
            validation.resolve_target_resolution({"resolution": "1280x720", "aspect_ratio": "16:9"}),
            (1280, 720),
        )
        self.assertEqual(
            validation.resolve_target_resolution({"aspect_ratio": "16:9"}), (1920, 1080)
        )
        self.assertEqual(validation.resolve_target_resolution({}), (1080, 1920))
        self.assertEqual(
            validation.resolve_target_resolution({"resolution": "malo", "aspect_ratio": "16:9"}),
            (1920, 1080),
        )

    def test_output_stem(self):
        path = Path("input_scripts/videolargo.json")
        self.assertEqual(validation.output_stem(path, {"slug": "oracion_paz"}), "oracion_paz")
        self.assertEqual(validation.output_stem(path, {"slug": "Mi Slug!!"}), "Mi_Slug")
        self.assertEqual(validation.output_stem(path, {"slug": "!!!"}), "videolargo")
        self.assertEqual(validation.output_stem(path, {}), "videolargo")


class TestStillFilters(unittest.TestCase):
    def test_slow_zoom_in_uses_zoompan_with_total_frames(self):
        result = main.build_still_image_filter(1, "v0", "slow_zoom_in", 2.0, 0, 1920, 1080)
        self.assertIn("zoompan=z='1+0.10*min(on/60,1)'", result)
        self.assertIn("d=60:s=1920x1080:fps=30", result)
        self.assertIn("trim=duration=2.000,setpts=PTS-STARTPTS", result)
        self.assertTrue(result.endswith("[v0]"))

    def test_slow_zoom_out_reverses_zoom(self):
        result = main.build_still_image_filter(1, "v0", "slow_zoom_out", 1.0, 0, 1080, 1920)
        self.assertIn("zoompan=z='1.10-0.10*min(on/30,1)'", result)
        self.assertIn("d=30:s=1080x1920:fps=30", result)

    def test_other_animations(self):
        breathing = main.build_still_image_filter(2, "v1", "subtle_breathing_zoom", 3.0, 1, 1080, 1920)
        self.assertIn("crop=1080:1920", breathing)
        self.assertIn("sin(t*0.8)", breathing)

        pan = main.build_still_image_filter(2, "v1", "slow_pan_right", 3.0, 1, 1920, 1080)
        self.assertIn("(iw-1920)*min(t/3.000,1)", pan)

        drift = main.build_still_image_filter(2, "v1", "gentle_drift_up", 3.0, 1, 1080, 1920)
        self.assertIn("(ih-1920)*(1-min(t/3.000,1))", drift)

        fallback = main.build_still_image_filter(2, "v1", "desconocida", 3.0, 0, 1080, 1920)
        self.assertIn("sin(t*0.22)", fallback)


class TestValidation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "profiles").mkdir()
        images = self.root / "assets" / "demo" / "images"
        images.mkdir(parents=True)
        (images / "a.jpg").write_bytes(b"jpg")
        (images / "b.gif").write_bytes(b"gif")
        (self.root / "profiles" / "demo.json").write_text(
            json.dumps(
                {
                    "tts_provider": "edge",
                    "voice": "es-CO-GonzaloNeural",
                    "rate": "-8%",
                    "pitch": "-6Hz",
                    "audio_eq": "bass=g=6:f=100:w=0.65",
                }
            ),
            encoding="utf-8",
        )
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
                {"id": 2, "narration": "Adiós mundo.", "image_file": "b.gif", "animation": "gentle_drift_up"},
            ],
        }

    def tearDown(self):
        self._tmp.cleanup()

    def _check(self, data=None, allow_fallback=False):
        self.script.write_text(
            json.dumps(self.minimal if data is None else data, ensure_ascii=False),
            encoding="utf-8",
        )
        return validation.validate_script_file(
            self.script, self.root, allow_image_fallback=allow_fallback
        )

    def test_valid_script(self):
        data, errors, warnings = self._check()
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertIsNotNone(data)

    def test_missing_image_fails_by_default(self):
        data = json.loads(json.dumps(self.minimal))
        data["scenes"][0]["image_file"] = "no_existe.jpg"
        _, errors, _ = self._check(data)
        self.assertTrue(any("imagen no encontrada" in e for e in errors), errors)

    def test_missing_image_allowed_with_flag(self):
        data = json.loads(json.dumps(self.minimal))
        data["scenes"][0]["image_file"] = "no_existe.jpg"
        _, errors, warnings = self._check(data, allow_fallback=True)
        self.assertEqual(errors, [])
        self.assertTrue(any("allow-image-fallback" in w for w in warnings), warnings)

    def test_resolution_aspect_conflict(self):
        data = json.loads(json.dumps(self.minimal))
        data["resolution"] = "1080x1920"
        _, errors, _ = self._check(data)
        self.assertTrue(any("contradice" in e for e in errors), errors)

    def test_odd_resolution_rejected(self):
        data = json.loads(json.dumps(self.minimal))
        data["resolution"] = "1921x1080"
        _, errors, _ = self._check(data)
        self.assertTrue(any("impares" in e for e in errors), errors)

    def test_invalid_aspect_rejected(self):
        data = json.loads(json.dumps(self.minimal))
        data["aspect_ratio"] = "4:3"
        _, errors, _ = self._check(data)
        self.assertTrue(any("aspect_ratio" in e for e in errors), errors)

    def test_subtitles_must_be_boolean(self):
        data = json.loads(json.dumps(self.minimal))
        data["subtitles"] = "false"
        _, errors, _ = self._check(data)
        self.assertTrue(any("'subtitles' debe ser booleano" in e for e in errors), errors)

    def test_unknown_animation(self):
        data = json.loads(json.dumps(self.minimal))
        data["scenes"][0]["animation"] = "slow_zoom_out"
        _, errors, _ = self._check(data)
        self.assertEqual(errors, [])
        data["scenes"][0]["animation"] = "inventada"
        _, errors, _ = self._check(data)
        self.assertTrue(any("animación no soportada" in e for e in errors), errors)

    def test_missing_animation(self):
        data = json.loads(json.dumps(self.minimal))
        del data["scenes"][0]["animation"]
        _, errors, _ = self._check(data)
        self.assertTrue(any("falta 'animation'" in e for e in errors), errors)

    def test_unknown_provider(self):
        (self.root / "profiles" / "demo.json").write_text(
            json.dumps({"tts_provider": "eleven_labs", "voice": "x", "audio_eq": "bass=g=5"}),
            encoding="utf-8",
        )
        _, errors, _ = self._check()
        self.assertTrue(any("proveedor no soportado" in e for e in errors), errors)

    def test_invalid_json(self):
        self.script.write_text("{ no es json", encoding="utf-8")
        data, errors, _ = validation.validate_script_file(self.script, self.root)
        self.assertIsNone(data)
        self.assertTrue(any("JSON inválido" in e for e in errors), errors)

    def test_utf8_bom_accepted(self):
        # PowerShell 5.1 (Set-Content -Encoding UTF8) y Notepad suelen guardar con BOM.
        self.script.write_text(
            json.dumps(self.minimal, ensure_ascii=False), encoding="utf-8-sig"
        )
        data, errors, warnings = validation.validate_script_file(self.script, self.root)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertIsNotNone(data)

    def test_profile_warnings_for_tech_like_profile(self):
        errors, warnings = validation.validate_profile("tech", {"voice": "x", "rate": "+5%", "pitch": "+0Hz"})
        self.assertEqual(errors, [])
        self.assertTrue(any("tts_provider" in w for w in warnings), warnings)
        self.assertTrue(any("audio_eq" in w for w in warnings), warnings)


if __name__ == "__main__":
    unittest.main()
