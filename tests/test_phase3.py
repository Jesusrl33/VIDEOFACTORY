"""Pruebas de la Fase 3: metadata YouTube, constructor de proyectos y validación."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import metadata
import project_builder
import validation


def sample_data(**overrides) -> dict:
    data = {
        "slug": "oracion_de_paz",
        "title": "Oración de paz y confianza",
        "profile": "religioso",
        "aspect_ratio": "16:9",
        "resolution": "1920x1080",
        "scenes": [
            {"narration": "Antes de empezar, busca un lugar tranquilo. Respira hondo."},
            {"narration": "Dios conoce tu cansancio y tu corazón. Descansa en Él."},
        ],
    }
    data.update(overrides)
    return data


class TestMetadata(unittest.TestCase):
    def test_long_metadata(self):
        meta = metadata.build_youtube_metadata(
            sample_data(),
            slug="oracion_de_paz",
            width=1920,
            height=1080,
            duration=62.036,
            profile_name="religioso",
            profile={
                "youtube_tags": ["Salmos", "oración de la noche"],
                "youtube_hashtags": ["#oracion", "#fe", "#Dios", "#meditacion"],
                "youtube_cta": "Suscríbete para más oraciones y meditaciones cristianas.",
                "youtube_excerpt_prefix": "🙏 ",
                "youtube_category_id": "22",
            },
        )
        self.assertEqual(meta["kind"], "long")
        self.assertEqual(meta["title"], "Oración de paz y confianza")
        self.assertEqual(meta["aspect_ratio"], "16:9")
        self.assertEqual(meta["duration_seconds"], 62.04)
        self.assertNotIn("#Shorts", meta["title"])
        self.assertEqual(meta["hashtags"][0], "#oracion")
        self.assertIn("Antes de empezar", meta["description"])
        self.assertIn("🙏", meta["description"])
        self.assertIn("#oracion", meta["description"])
        self.assertIn("Suscríbete", meta["description"])
        self.assertIn("Salmos", meta["tags"])
        self.assertIn("oración de la noche", meta["tags"])
        self.assertLessEqual(len(meta["tags_string"]), 500)
        self.assertIn(", ", meta["tags_string"])
        self.assertFalse(meta["made_for_kids"])
        self.assertEqual(meta["category_id"], "22")

    def test_neutral_metadata_without_profile_texts(self):
        """Sin textos de YouTube en el perfil se usan defaults neutros (no religiosos)."""
        meta = metadata.build_youtube_metadata(
            sample_data(
                title="Tutorial de cocina rápida", profile="generico",
                scenes=[{"narration": "Hoy preparamos una receta sencilla y rápida. Solo necesitas tres ingredientes."}],
            ),
            slug="tutorial_cocina",
            width=1920,
            height=1080,
            duration=45.0,
            profile_name="generico",
            profile={"youtube_category_id": "26"},
        )
        self.assertEqual(meta["hashtags"], ["#video", "#contenido"])
        self.assertIn("Suscríbete al canal para ver más vídeos.", meta["description"])
        for word in ("oración", "oracion", "Dios", "fe ", "Biblia", "cristian"):
            self.assertNotIn(word.lower(), meta["description"].lower())
        self.assertNotIn("oracion", meta["tags"])
        self.assertNotIn("Dios", meta["tags"])
        self.assertEqual(meta["category_id"], "26")
        self.assertIn("video", meta["tags"])
        self.assertIn("contenido", meta["tags"])

    def test_profile_hashtags_override_defaults(self):
        meta = metadata.build_youtube_metadata(
            sample_data(
                title="Receta de arepas", profile="cocina",
                scenes=[{"narration": "Hoy hacemos arepas caseras."}],
            ),
            slug="receta_arepas", width=1080, height=1920, duration=40,
            profile_name="cocina",
            profile={
                "youtube_hashtags": ["#cocina", "#recetas"],
                "youtube_tags": ["arepas", "cocina casera"],
                "youtube_cta": "Suscríbete para más recetas.",
                "youtube_excerpt_prefix": "🍳 ",
            },
        )
        self.assertEqual(meta["hashtags"][0], "#Shorts")
        self.assertIn("#cocina", meta["hashtags"])
        self.assertIn("arepas", meta["tags"])
        self.assertIn("Suscríbete para más recetas.", meta["description"])
        self.assertIn("🍳", meta["description"])

    def test_short_metadata_adds_shorts(self):
        meta = metadata.build_youtube_metadata(
            sample_data(mode="short", aspect_ratio="9:16", resolution="1080x1920"),
            slug="salmo_91_refugio",
            width=1080,
            height=1920,
            duration=64.718,
            profile_name="religioso",
        )
        self.assertEqual(meta["kind"], "short")
        self.assertTrue(meta["title"].endswith(" #Shorts"))
        self.assertLessEqual(len(meta["title"]), 100)
        self.assertEqual(meta["hashtags"][0], "#Shorts")
        self.assertIn("#Shorts", meta["description"])
        self.assertIn("Shorts", meta["tags"])

    def test_short_title_does_not_duplicate_shorts(self):
        meta = metadata.build_youtube_metadata(
            sample_data(title="Salmo 91 #shorts", mode="short"),
            slug="s", width=1080, height=1920, duration=30, profile_name="religioso",
        )
        self.assertEqual(meta["title"], "Salmo 91 #shorts")

    def test_title_truncation_respects_limit(self):
        long_title = "Oración muy larga " + "de paz y confianza " * 12
        meta = metadata.build_youtube_metadata(
            sample_data(title=long_title, mode="short"),
            slug="s", width=1080, height=1920, duration=30, profile_name="religioso",
        )
        self.assertLessEqual(len(meta["title"]), 100)
        self.assertTrue(meta["title"].endswith(" #Shorts"))
        self.assertFalse(meta["title"].rstrip("#Shorts ").endswith("…"))

    def test_custom_description_and_hashtags(self):
        meta = metadata.build_youtube_metadata(
            sample_data(
                description="Mi descripción personalizada.",
                hashtags=["paz", "#Fe", "fe", "amor de Dios"],
                tags=["oración", "oracion", "  paz  "],
                made_for_kids=True,
            ),
            slug="x", width=1920, height=1080, duration=10, profile_name="religioso",
        )
        self.assertTrue(meta["description"].startswith("Mi descripción personalizada."))
        self.assertIn("#paz #Fe #amordeDios", meta["description"])
        self.assertEqual(meta["hashtags"], ["#paz", "#Fe", "#amordeDios"])
        # sin duplicar 'oración'/'oracion' ni 'paz'
        lowered = [t.lower() for t in meta["tags"]]
        self.assertEqual(len(lowered), len(set(lowered)))
        self.assertIn("paz", lowered)
        self.assertTrue(meta["made_for_kids"])

    def test_tags_dedupe_ignore_accents_and_case(self):
        meta = metadata.build_youtube_metadata(
            sample_data(tags=["oración", "Oracion", "  ORACIÓN  ", "fe", "FE"]),
            slug="x", width=1920, height=1080, duration=10, profile_name="religioso",
        )
        lowered = [t.lower() for t in meta["tags"]]
        self.assertEqual(lowered.count("oración"), 1)
        self.assertNotIn("oracion", lowered)
        self.assertEqual(lowered.count("fe"), 1)

    def test_tags_fit_limit(self):
        data = sample_data(tags=[f"etiqueta larga número {i} con texto" for i in range(80)])
        meta = metadata.build_youtube_metadata(
            data, slug="x", width=1920, height=1080, duration=10, profile_name="religioso",
        )
        self.assertLessEqual(len(meta["tags_string"]), 500)

    def test_write_files(self):
        meta = metadata.build_youtube_metadata(
            sample_data(), slug="oracion_de_paz", width=1920, height=1080,
            duration=12.5, profile_name="religioso",
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            json_path, txt_path = metadata.write_youtube_metadata(out, meta)
            loaded = json.loads(json_path.read_text(encoding="utf-8"))
            text = txt_path.read_text(encoding="utf-8")
        self.assertEqual(loaded["title"], meta["title"])
        self.assertIn("TÍTULO", text)
        self.assertIn("DESCRIPCIÓN", text)
        self.assertIn("ETIQUETAS", text)
        self.assertIn(meta["title"], text)
        self.assertIn("Vídeo largo (16:9)", text)


class TestProjectBuilder(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        (self.root / "profiles").mkdir()
        (self.root / "profiles" / "religioso.json").write_text(
            json.dumps({
                "tts_provider": "edge",
                "voice": "es-CO-GonzaloNeural",
                "rate": "-8%",
                "pitch": "-6Hz",
                "audio_eq": "bass=g=6:f=100:w=0.65",
            }),
            encoding="utf-8",
        )
        (self.root / "assets" / "religioso" / "images").mkdir(parents=True)
        (self.root / "input_scripts").mkdir()
        self.src = self.root / "origen"
        self.src.mkdir()
        self.img_a = self.src / "Amanecer (1).jpg"
        self.img_b = self.src / "noche.gif"
        self.img_c = self.src / "extra.png"
        self.music = self.src / "paz interior.mp3"
        self.img_a.write_bytes(b"jpg-a")
        self.img_b.write_bytes(b"gif-b")
        self.img_c.write_bytes(b"png-c")
        self.music.write_bytes(b"ID3-music")

    def tearDown(self):
        self._tmp.cleanup()

    def test_slugify_title(self):
        self.assertEqual(project_builder.slugify_title("Oración de paz y confianza"), "oracion_de_paz_y_confianza")
        self.assertEqual(project_builder.slugify_title("  ¡SALMO 91: Refugio!  "), "salmo_91_refugio")
        self.assertEqual(project_builder.slugify_title("¿¿??"), "")

    def test_unique_slug(self):
        scripts = self.root / "input_scripts"
        self.assertEqual(project_builder.unique_slug("oracion", scripts), "oracion")
        (scripts / "oracion.json").write_text("{}", encoding="utf-8")
        self.assertEqual(project_builder.unique_slug("oracion", scripts), "oracion_2")
        (scripts / "oracion_2.json").write_text("{}", encoding="utf-8")
        self.assertEqual(project_builder.unique_slug("oracion", scripts), "oracion_3")
        self.assertEqual(project_builder.unique_slug("oracion", scripts, reserved={"oracion_3"}), "oracion_4")

    def test_split_text_paragraphs(self):
        text = "Primer párrafo.\r\n\r\n  Segundo párrafo  con   espacios.\n\n\nTercero."
        self.assertEqual(
            project_builder.split_text_into_scenes(text),
            ["Primer párrafo.", "Segundo párrafo con espacios.", "Tercero."],
        )
        self.assertEqual(project_builder.split_text_into_scenes("   "), [])

    def test_split_text_single_block_groups_sentences(self):
        text = "Uno. Dos. Tres. Cuatro. Cinco."
        self.assertEqual(
            project_builder.split_text_into_scenes(text),
            ["Uno. Dos.", "Tres. Cuatro.", "Cinco."],
        )
        self.assertEqual(project_builder.split_text_into_scenes("Solo una frase."), ["Solo una frase."])

    def test_create_project_short_with_music(self):
        text = "Primera escena.\n\nSegunda escena.\n\nTercera escena."
        script_path, data = project_builder.create_project(
            title="Oración de paz",
            text=text,
            image_files=[self.img_a, self.img_b],
            music_file=self.music,
            profile="religioso",
            aspect="9:16",
            subtitles=True,
            root=self.root,
        )
        self.assertEqual(script_path, self.root / "input_scripts" / "oracion_de_paz.json")
        self.assertTrue(script_path.is_file())
        saved = json.loads(script_path.read_text(encoding="utf-8"))
        self.assertEqual(saved, data)
        self.assertEqual(data["slug"], "oracion_de_paz")
        self.assertEqual(data["mode"], "short")
        self.assertEqual(data["aspect_ratio"], "9:16")
        self.assertEqual(data["resolution"], "1080x1920")
        self.assertEqual(len(data["scenes"]), 3)
        self.assertEqual(
            [scene["image_file"] for scene in data["scenes"]],
            ["oracion_de_paz_01_Amanecer_1.jpg", "oracion_de_paz_02_noche.gif",
             "oracion_de_paz_01_Amanecer_1.jpg"],
        )
        self.assertEqual(
            [scene["animation"] for scene in data["scenes"]],
            ["slow_zoom_in", "subtle_breathing_zoom", "gentle_drift_up"],
        )
        self.assertEqual([scene["id"] for scene in data["scenes"]], [1, 2, 3])
        images_dir = self.root / "assets" / "religioso" / "images"
        self.assertEqual((images_dir / "oracion_de_paz_01_Amanecer_1.jpg").read_bytes(), b"jpg-a")
        self.assertEqual((images_dir / "oracion_de_paz_02_noche.gif").read_bytes(), b"gif-b")
        self.assertIn("music_file", data)
        self.assertTrue(data["music_file"].startswith("assets/religioso/music/oracion_de_paz_"))
        music_path = self.root / data["music_file"]
        self.assertTrue(music_path.is_file())
        self.assertEqual(music_path.read_bytes(), b"ID3-music")

        # El guion generado pasa la validación completa.
        validated, errors, warnings = validation.validate_script_file(script_path, self.root)
        self.assertEqual(errors, [], warnings)
        self.assertIsNotNone(validated)

    def test_create_project_long_landscape_and_unique_slug(self):
        script1, data1 = project_builder.create_project(
            title="Oración de paz",
            text="Una sola frase de prueba.",
            image_files=[self.img_a],
            aspect="16:9",
            root=self.root,
        )
        self.assertEqual(data1["mode"], "long")
        self.assertEqual(data1["resolution"], "1920x1080")
        script2, data2 = project_builder.create_project(
            title="Oración de paz",
            text="Otra frase.",
            image_files=[self.img_a],
            aspect="16:9",
            root=self.root,
        )
        self.assertEqual(script1.name, "oracion_de_paz.json")
        self.assertEqual(script2.name, "oracion_de_paz_2.json")
        self.assertEqual(data2["slug"], "oracion_de_paz_2")
        self.assertNotEqual(data1["scenes"][0]["image_file"], data2["scenes"][0]["image_file"])

    def test_existing_library_image_is_reused_in_place(self):
        images_dir = self.root / "assets" / "religioso" / "images"
        seed = images_dir / "seed.jpg"
        seed.write_bytes(b"seed")
        script_path, data = project_builder.create_project(
            title="Semilla", text="Hola.", image_files=[seed], root=self.root,
        )
        self.assertEqual(data["scenes"][0]["image_file"], "seed.jpg")
        self.assertEqual(sorted(p.name for p in images_dir.iterdir()), ["seed.jpg"])

    def test_duplicate_source_image_imported_once(self):
        _, data = project_builder.create_project(
            title="Duplicada",
            text="Escena uno.\n\nEscena dos.",
            image_files=[self.img_a, self.img_a],
            root=self.root,
        )
        self.assertEqual(data["scenes"][0]["image_file"], data["scenes"][1]["image_file"])
        images = list((self.root / "assets" / "religioso" / "images").iterdir())
        self.assertEqual(len(images), 1)

    def test_errors(self):
        with self.assertRaises(ValueError):
            project_builder.create_project(
                title="", text="Hola.", image_files=[self.img_a], root=self.root,
            )
        with self.assertRaises(ValueError):
            project_builder.create_project(
                title="T", text="   ", image_files=[self.img_a], root=self.root,
            )
        with self.assertRaises(ValueError):
            project_builder.create_project(
                title="T", text="Hola.", image_files=[], root=self.root,
            )
        with self.assertRaises(FileNotFoundError):
            project_builder.create_project(
                title="T", text="Hola.", image_files=[self.root / "no.jpg"], root=self.root,
            )
        bad = self.src / "nota.txt"
        bad.write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            project_builder.create_project(
                title="T", text="Hola.", image_files=[bad], root=self.root,
            )
        with self.assertRaises(ValueError):
            project_builder.create_project(
                title="T", text="Hola.", image_files=[self.img_a], aspect="4:3", root=self.root,
            )
        with self.assertRaises(FileNotFoundError):
            project_builder.create_project(
                title="T", text="Hola.", image_files=[self.img_a], profile="inexistente", root=self.root,
            )
        with self.assertRaises(ValueError):
            project_builder.create_project(
                title="T", text="Hola.", image_files=[self.img_a], music_file=bad, root=self.root,
            )


class TestValidationPhase3(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "profiles").mkdir()
        (self.root / "profiles" / "demo.json").write_text(
            json.dumps({"tts_provider": "edge", "voice": "x", "audio_eq": "bass=g=5"}),
            encoding="utf-8",
        )
        images = self.root / "assets" / "demo" / "images"
        images.mkdir(parents=True)
        (images / "a.jpg").write_bytes(b"jpg")
        self.script = self.root / "scripts" / "demo.json"
        self.script.parent.mkdir()
        self.base = {
            "slug": "demo",
            "title": "Demo",
            "profile": "demo",
            "mode": "long",
            "aspect_ratio": "16:9",
            "resolution": "1920x1080",
            "scenes": [{"narration": "Hola mundo.", "image_file": "a.jpg", "animation": "slow_zoom_in"}],
        }

    def tearDown(self):
        self._tmp.cleanup()

    def _check(self, data):
        self.script.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return validation.validate_script_file(self.script, self.root)

    def test_valid_mode_long_and_short(self):
        _, errors, _ = self._check(self.base)
        self.assertEqual(errors, [])
        short = {**self.base, "mode": "short", "aspect_ratio": "9:16", "resolution": "1080x1920"}
        _, errors, _ = self._check(short)
        self.assertEqual(errors, [])

    def test_mode_contradiction(self):
        _, errors, _ = self._check({**self.base, "mode": "short"})
        self.assertTrue(any("contradice" in e for e in errors), errors)
        short_landscape = {**self.base, "mode": "long", "aspect_ratio": "9:16", "resolution": "1080x1920"}
        _, errors, _ = self._check(short_landscape)
        self.assertTrue(any("contradice" in e for e in errors), errors)
        _, errors, _ = self._check({**self.base, "mode": "vertical"})
        self.assertTrue(any("'mode' inválido" in e for e in errors), errors)

    def test_metadata_field_types(self):
        good = {
            **self.base,
            "description": "Texto",
            "tags": ["fe", "oración"],
            "hashtags": ["#fe"],
            "made_for_kids": False,
            "language": "es",
        }
        _, errors, _ = self._check(good)
        self.assertEqual(errors, [])
        bad = {
            **self.base,
            "description": 123,
            "tags": ["ok", 4],
            "hashtags": 5,
            "made_for_kids": "no",
            "language": "",
        }
        _, errors, _ = self._check(bad)
        self.assertEqual(len(errors), 5, errors)

    def test_profile_youtube_tags(self):
        errors, _ = validation.validate_profile("demo", {"youtube_tags": ["fe", "oración"]})
        self.assertEqual(errors, [])
        errors, _ = validation.validate_profile("demo", {"youtube_tags": "fe"})
        self.assertEqual(len(errors), 1, errors)
        errors, _ = validation.validate_profile("demo", {"youtube_tags": ["fe", " "]})
        self.assertEqual(len(errors), 1, errors)


if __name__ == "__main__":
    unittest.main()
