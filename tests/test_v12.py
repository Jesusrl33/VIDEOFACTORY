"""Pruebas unitarias para las novedades de VIDEOFACTORY v1.2:
- Catálogo de voces Edge TTS (voices.py)
- Override de voz/rate/pitch por guion (validation.py, project_builder.py, main.py)
- Botones de limpiar y temas visuales (gui_app.py)
"""
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import gui_app
import main as pipeline
import project_builder
import validation
import voices

REPO = Path(__file__).resolve().parent.parent


def make_voice_env(tmp: Path) -> None:
    """Prepara tmp con el perfil 'generico' y un pool de imágenes."""
    (tmp / "profiles").mkdir(parents=True, exist_ok=True)
    gen = REPO / "profiles" / "generico.json"
    if gen.is_file():
        shutil.copyfile(gen, tmp / "profiles" / gen.name)
    img_dir = tmp / "assets" / "generico" / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "a.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 30)


class TestVoicesCatalog(unittest.TestCase):
    def test_voices_list_not_empty(self):
        self.assertGreaterEqual(len(voices.EDGE_VOICES), 8)
        ids = [v[0] for v in voices.EDGE_VOICES]
        self.assertIn("es-MX-JorgeNeural", ids)
        self.assertIn("es-ES-AlvaroNeural", ids)
        self.assertIn("es-CO-GonzaloNeural", ids)

    def test_voice_label_and_id_roundtrip(self):
        label = voices.voice_label("es-MX-JorgeNeural")
        self.assertIn("Jorge", label)
        recovered = voices.voice_id(label)
        self.assertEqual(recovered, "es-MX-JorgeNeural")

    def test_voice_id_custom_and_fallback(self):
        custom = voices.voice_id("Personalizada (es-CL-LorenzoNeural)")
        self.assertEqual(custom, "es-CL-LorenzoNeural")
        fb = voices.voice_id("", fallback="es-ES-ElviraNeural")
        self.assertEqual(fb, "es-ES-ElviraNeural")


class TestVoiceOverrides(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vf_test_voice_"))
        make_voice_env(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _base_data(self) -> dict:
        return project_builder.build_script_dict(
            title="Prueba",
            text="Hola mundo.\n\nSegunda frase de prueba.",
            images=["a.jpg"],
            slug="prueba",
            profile="generico",
        )

    def test_validation_accepts_valid_voice_rate_pitch(self):
        data = self._base_data()
        data["voice"] = "es-MX-JorgeNeural"
        data["rate"] = "-4%"
        data["pitch"] = "-2Hz"
        errors, warnings = validation.validate_script_data(
            data, self.tmp / "guion.json", self.tmp
        )
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_validation_rejects_malformed_rate_or_pitch(self):
        data = self._base_data()
        data["voice"] = ""
        data["rate"] = "rapido"
        data["pitch"] = "alto"
        errors, _ = validation.validate_script_data(data, self.tmp / "guion.json", self.tmp)
        self.assertTrue(any("'voice'" in e for e in errors))
        self.assertTrue(any("'rate'" in e for e in errors))
        self.assertTrue(any("'pitch'" in e for e in errors))

    def test_project_builder_includes_voice_in_script(self):
        img = self.tmp / "a.jpg"
        img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 30)
        script_path, data = project_builder.create_project(
            title="Vídeo con voz personalizada",
            text="Primera frase de prueba.\n\nSegunda frase de prueba.",
            image_files=[img],
            voice="es-ES-AlvaroNeural",
            root=self.tmp,
        )
        self.assertTrue(script_path.is_file())
        self.assertEqual(data.get("voice"), "es-ES-AlvaroNeural")
        loaded = json.loads(script_path.read_text(encoding="utf-8"))
        self.assertEqual(loaded.get("voice"), "es-ES-AlvaroNeural")

    def test_apply_script_overrides_to_profile(self):
        profile = {"voice": "voz-base", "rate": "0%", "pitch": "0Hz"}
        script_data = {"voice": "voz-nueva", "rate": "+10%"}
        pipeline.apply_script_overrides(profile, script_data)
        self.assertEqual(profile["voice"], "voz-nueva")
        self.assertEqual(profile["rate"], "+10%")
        self.assertEqual(profile["pitch"], "0Hz")

    def test_subtitle_layout_size_and_color(self):
        small = pipeline.build_subtitle_layout(1920, 1080, size="small")
        normal = pipeline.build_subtitle_layout(1920, 1080)
        large = pipeline.build_subtitle_layout(1920, 1080, size="large")
        self.assertLess(small["font_size"], normal["font_size"])
        self.assertLess(normal["font_size"], large["font_size"])
        yellow = pipeline.build_subtitle_layout(1920, 1080, color="yellow")
        self.assertEqual(normal["primary_colour"], "&H00FFFFFF")
        self.assertEqual(yellow["primary_colour"], "&H0000FFFF")

    def test_script_dict_includes_subtitle_style(self):
        data = project_builder.build_script_dict(
            title="Prueba", text="Hola mundo.", images=["a.jpg"], slug="prueba",
            subtitle_size="large", subtitle_color="yellow",
        )
        self.assertEqual(data["subtitle_size"], "large")
        self.assertEqual(data["subtitle_color"], "yellow")
        default = project_builder.build_script_dict(
            title="Prueba", text="Hola mundo.", images=["a.jpg"], slug="prueba2",
        )
        self.assertNotIn("subtitle_size", default)
        self.assertNotIn("subtitle_color", default)

    def test_validation_rejects_bad_subtitle_options(self):
        data = self._base_data()
        data["subtitle_size"] = "gigante"
        data["subtitle_color"] = "rosa"
        errors, _ = validation.validate_script_data(data, self.tmp / "guion.json", self.tmp)
        self.assertTrue(any("'subtitle_size'" in e for e in errors))
        self.assertTrue(any("'subtitle_color'" in e for e in errors))


class TestCancelAndProgress(unittest.TestCase):
    def tearDown(self):
        pipeline.set_cancel_event(None)
        pipeline.set_progress_callback(None)

    def test_cancel_check_raises_only_when_set(self):
        event = threading.Event()
        pipeline.set_cancel_event(event)
        pipeline._check_cancel()  # sin cancelar no lanza
        event.set()
        with self.assertRaises(pipeline.RenderCancelled):
            pipeline._check_cancel()

    def test_progress_callback_clamps_values(self):
        seen: list[tuple] = []
        pipeline.set_progress_callback(lambda pct, msg: seen.append((pct, msg)))
        pipeline._report_progress(42, "hola")
        pipeline._report_progress(150, "alto")
        pipeline._report_progress(-3, "bajo")
        self.assertEqual(seen[0], (42.0, "hola"))
        self.assertEqual(seen[1][0], 100.0)
        self.assertEqual(seen[2][0], 0.0)

    def test_run_ffmpeg_logged_cancels_child_process(self):
        tmp = Path(tempfile.mkdtemp(prefix="vf_cancel_"))
        event = threading.Event()
        timer = threading.Timer(0.6, event.set)
        pipeline.set_cancel_event(event)
        timer.start()
        started = time.time()
        try:
            with self.assertRaises(pipeline.RenderCancelled):
                pipeline._run_ffmpeg_logged(
                    [sys.executable, "-c", "import time; time.sleep(30)"],
                    tmp,
                    tmp / "child.log",
                )
            self.assertLess(time.time() - started, 15)
        finally:
            timer.cancel()
            shutil.rmtree(tmp, ignore_errors=True)


class TestParallelTTS(unittest.TestCase):
    def test_build_audio_and_srt_synthesizes_all_phrases(self):
        import asyncio

        tmp = Path(tempfile.mkdtemp(prefix="vf_parallel_"))
        seen: list[str] = []

        async def fake_synth(text, profile, out_mp3, **_kw):
            await asyncio.sleep(0)
            seen.append(text)
            Path(out_mp3).write_bytes(b"mp3")
            return {"provider": "edge", "cached": False}

        def fake_master(out_dir, raw_wav, final_wav, final_mp3, profile):
            Path(final_wav).write_bytes(b"wav")
            Path(final_mp3).write_bytes(b"mp3")
            return {"two_pass": False, "loudness_i": -16.0, "true_peak": -1.5}

        scenes = [
            {"narration": "Primera frase de prueba. Segunda frase de prueba.",
             "resolved_image": "a.jpg", "animation": "slow_zoom_in"},
            {"narration": "Tercera frase distinta.", "resolved_image": "b.jpg",
             "animation": "slow_zoom_out"},
        ]
        layout = pipeline.build_subtitle_layout(1920, 1080)
        try:
            with patch.object(pipeline, "synthesize_speech", side_effect=fake_synth), \
                 patch.object(pipeline, "_decode_to_wav", side_effect=lambda src, dst: 1.0), \
                 patch.object(pipeline, "make_silence_wav", side_effect=lambda f, d: Path(f).write_bytes(b"x")), \
                 patch.object(
                     pipeline, "get_audio_duration_seconds",
                     side_effect=lambda p: 0.3 if "silence" in Path(p).name else 3.6,
                 ), \
                 patch.object(pipeline, "write_subtitles", return_value=None), \
                 patch.object(pipeline, "_master_audio", side_effect=fake_master), \
                 patch.object(pipeline, "_run_audio_ffmpeg", return_value=None):
                timings, cues = asyncio.run(
                    pipeline.build_audio_and_srt(
                        scenes, {"tts_provider": "edge"}, tmp, layout=layout
                    )
                )
            self.assertEqual(len(seen), 3, seen)
            self.assertEqual(sorted(seen), sorted([
                "Primera frase de prueba.", "Segunda frase de prueba.", "Tercera frase distinta.",
            ]))
            self.assertEqual(len(timings), 2)
            self.assertGreaterEqual(len(cues), 3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestGuiThemeAndClear(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vf_gui_v12_"))
        for d in ("profiles", "assets", "input_scripts", "output", "cache"):
            (self.tmp / d).mkdir(parents=True, exist_ok=True)
        gen = REPO / "profiles" / "generico.json"
        if gen.is_file():
            shutil.copyfile(gen, self.tmp / "profiles" / gen.name)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_themes_definition_contains_both(self):
        self.assertIn("pixel", gui_app.THEMES)
        self.assertIn("crt", gui_app.THEMES)
        self.assertIn("crystal", gui_app.THEMES)
        self.assertIn("aero", gui_app.THEMES)
        # Todos deben tener las mismas claves esenciales
        keys_pixel = set(gui_app.THEMES["pixel"].keys())
        for name, theme in gui_app.THEMES.items():
            self.assertEqual(keys_pixel, set(theme.keys()), f"claves distintas en {name}")
        self.assertEqual(set(gui_app.THEME_ORDER), set(gui_app.THEMES))

    def test_clear_functions_logic(self):
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        gui_app.ensure_user_data = lambda: self.tmp
        project_builder.ensure_user_data = lambda: self.tmp
        try:
            app = gui_app.VideoFactoryApp(root)
            # Limpiar datos
            app.title_var.set("Mi título")
            app.aspect_var.set("9:16")
            app._clear_data()
            self.assertEqual(app.title_var.get(), "")
            self.assertEqual(app.aspect_var.get(), "16:9")

            # Limpiar narración
            app.narration_text.insert("1.0", "Texto de prueba")
            self.assertEqual(app._narration_text(), "Texto de prueba")
            app._clear_narration()
            self.assertEqual(app._narration_text(), "")

            # Limpiar imágenes
            app.image_paths = [Path("img1.jpg"), Path("img2.jpg")]
            app._clear_images()
            self.assertEqual(len(app.image_paths), 0)

            # Restablecer opciones
            app.music_enabled_var.set(True)
            app.pause_phrase_var.set("1.5")
            app._reset_options()
            self.assertFalse(app.music_enabled_var.get())
            self.assertEqual(app.pause_phrase_var.get(), f"{project_builder.DEFAULT_PAUSE_PHRASES:.2f}")

            # Limpiar registro
            app._append_log("Línea 1")
            self.assertIn("Línea 1", app.log_text.get("1.0", "end-1c"))
            app._clear_log()
            self.assertEqual(app.log_text.get("1.0", "end-1c").strip(), "")

            # Botón de cristal (tema aero): API compatible con state/invoke/text
            saved_colors = dict(gui_app.COLORS)
            try:
                gui_app.COLORS.update(gui_app.THEMES["aero"])
                clicks: list[int] = []
                glass = gui_app.GlassButton(root, "Probar", lambda: clicks.append(1))
                self.assertEqual(glass.cget("text"), "Probar")
                glass.state(["disabled"])
                glass.invoke()
                self.assertEqual(clicks, [])
                glass.state(["!disabled"])
                glass.invoke()
                self.assertEqual(clicks, [1])
                glass.configure(text="Otro")
                self.assertEqual(glass.cget("text"), "Otro")
            finally:
                gui_app.COLORS.clear()
                gui_app.COLORS.update(saved_colors)

            # Cancelar y progreso durante la generación
            app._set_running(True)
            self.assertTrue(app._cancel_btn.instate(["!disabled"]))
            app._on_cancel()
            self.assertTrue(app._cancel_event.is_set())
            self.assertTrue(app._cancel_btn.instate(["disabled"]))
            app._queue.put(("progress", (50, "Mitad")))
            app._poll_queue()
            self.assertAlmostEqual(float(app.progress.cget("value")), 50.0)
            self.assertEqual(app.status_var.get(), "Mitad")
            app._queue.put(("cancelled", None))
            app._poll_queue()
            self.assertFalse(app._running)
            self.assertEqual(app.status_var.get(), "Generación cancelada.")

            # Borrador y preferencias persistentes
            gui_app.messagebox.askokcancel = lambda *a, **k: True
            pic = self.tmp / "pic.jpg"
            pic.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 30)
            app.title_var.set("Título borrador")
            app.narration_text.insert("1.0", "Texto del borrador")
            app.image_paths = [pic]
            app._save_draft()
            self.assertTrue((self.tmp / "cache" / "draft.json").is_file())
            app.title_var.set("")
            app.narration_text.delete("1.0", "end")
            app.image_paths = []
            app._restore_draft()
            self.assertEqual(app.title_var.get(), "Título borrador")
            self.assertIn("Texto del borrador", app.narration_text.get("1.0", "end-1c"))
            self.assertEqual(len(app.image_paths), 1)
            app._new_project()
            self.assertEqual(app.title_var.get(), "")
            self.assertEqual(app._narration_text(), "")
            self.assertFalse((self.tmp / "cache" / "draft.json").exists())
            app._save_ui_settings(geometry="1080x990+120+80")
            self.assertEqual(app._load_ui_settings()["geometry"], "1080x990+120+80")
            app._saved_geometry = "1080x990+120+80"
            self.assertTrue(app._apply_saved_geometry())
            app._saved_geometry = "1x1+0+0"
            self.assertFalse(app._apply_saved_geometry())

            # Velocidad y tono de la voz
            app.rate_var.set(-7)
            app.pitch_var.set(3)
            app._on_tune_changed()
            self.assertEqual(app.rate_label_var.get(), "-7%")
            self.assertEqual(app.pitch_label_var.get(), "+3 Hz")
            self.assertEqual(app._current_rate(), "-7%")
            self.assertEqual(app._current_pitch(), "+3Hz")
            self.assertEqual(app._parse_rate("-12%"), -12)
            self.assertEqual(app._parse_pitch("+4Hz"), 4)
            app._on_profile_changed()  # vuelve a los valores del perfil
            profile = app._profile_data(app.profile_var.get())
            self.assertEqual(app._current_rate(), str(profile.get("rate", "-4%")))

            # Cola de trabajos (sin lanzar un render real)
            started: list[dict] = []
            app._run_worker = lambda req: started.append(req)
            app._job_queue.append({"title": "Uno", "aspect": "16:9", "profile": "generico"})
            app._job_queue.append({"title": "Dos", "aspect": "16:9", "profile": "generico"})
            app._update_queue_button()
            self.assertIn("2", app.queue_btn.cget("text"))
            app._set_running(False)
            app._start_next_job()
            time.sleep(0.05)
            self.assertEqual(started[0]["title"], "Uno")
            self.assertEqual(len(app._job_queue), 1)
            app._set_running(False)
            app._job_queue.clear()
            app._update_queue_button()
            self.assertEqual(app.queue_btn.cget("text"), "Añadir a cola")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
