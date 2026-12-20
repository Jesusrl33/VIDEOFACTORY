"""VIDEOFACTORY — app de escritorio para crear vídeos con voz, imágenes y subtítulos.

Uso normal:
    .\\.venv\\Scripts\\pythonw.exe gui_app.py
    (o doble clic en iniciar_app.bat)

Uso desde línea de comandos:
    python gui_app.py --self-test   (comprueba entorno sin abrir la ventana)
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import webbrowser
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

import help_text
import main as pipeline
import voices
import youtube_uploader
from version import APP_VERSION
from paths import bundle_dir, data_dir, ensure_user_data
from project_builder import (
    DEFAULT_MUSIC_VOLUME_DB,
    DEFAULT_PAUSE_PHRASES,
    DEFAULT_PAUSE_SCENES,
    MUSIC_EXTENSIONS,
    create_project,
    default_profile_for,
    split_text_into_scenes,
)
from validation import IMAGE_EXTENSIONS, ValidationError

import gui_theme
from gui_theme import (
    COLORS,
    DISPLAY_FAMILY,
    MONO_FAMILY,
    THEME_ORDER,
    THEMES,
    UI_FAMILY,
    WALLPAPER_NAME,
    GlassButton,
    _hex_rgb,
    _theme_asset,
)


def _detect_fonts(root: tk.Misc) -> None:
    """Detecta fuentes del sistema y actualiza también las copias locales."""
    global UI_FAMILY, MONO_FAMILY, DISPLAY_FAMILY
    gui_theme.detect_fonts(root)
    UI_FAMILY = gui_theme.UI_FAMILY
    MONO_FAMILY = gui_theme.MONO_FAMILY
    DISPLAY_FAMILY = gui_theme.DISPLAY_FAMILY


APP_TITLE = "VIDEOFACTORY"

PRIVACY_MAP = {"Privado": "private", "No listado": "unlisted", "Público": "public"}
SUBTITLE_SIZE_MAP = {"Normal": "normal", "Pequeño": "small", "Grande": "large"}
SUBTITLE_COLOR_MAP = {"Blanco": "white", "Amarillo": "yellow"}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform.startswith("win") else 0

IMAGE_PATTERNS = " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS))
MUSIC_PATTERNS = " ".join(f"*{ext}" for ext in sorted(MUSIC_EXTENSIONS))
PRONOUNCEABLE_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]")


class _QueueWriter(io.TextIOBase):
    """Sustituto de stdout/stderr que envía líneas completas a la cola de la GUI."""

    encoding = "utf-8"

    def __init__(self, target_queue: queue.Queue):
        self._queue = target_queue
        self._buffer = ""

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if not text:
            return 0
        normalized = str(text).replace("\r\n", "\n").replace("\r", "\n")
        self._buffer += normalized
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line.strip():
                self._queue.put(("log", line.rstrip()))
        return len(text)

    def flush(self) -> None:
        pending = self._buffer.strip()
        self._buffer = ""
        if pending:
            self._queue.put(("log", pending))


class VideoFactoryApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.base = ensure_user_data()
        _detect_fonts(root)
        settings = self._load_ui_settings()
        saved_theme = str(settings.get("theme") or "").strip()
        self.theme_name = saved_theme if saved_theme in THEMES else "pixel"
        self._saved_geometry = str(settings.get("geometry") or "").strip()
        COLORS.clear()
        COLORS.update(THEMES.get(self.theme_name, THEMES["pixel"]))
        self.profiles = self._load_profiles()
        self._ffmpeg_ok = self._check_ffmpeg()

        self.title_var = tk.StringVar()
        self.aspect_var = tk.StringVar(value="16:9")
        default_profile = default_profile_for(self.base)
        if default_profile not in self.profiles:
            default_profile = self.profiles[0] if self.profiles else "generico"
        self._default_profile = default_profile
        self.profile_var = tk.StringVar(value=default_profile)
        self.voice_var = tk.StringVar(value=self._profile_voice_label(default_profile))
        _default_voice = self._profile_data(default_profile)
        self.rate_var = tk.DoubleVar(value=self._parse_rate(_default_voice.get("rate")))
        self.pitch_var = tk.DoubleVar(value=self._parse_pitch(_default_voice.get("pitch")))
        self.rate_label_var = tk.StringVar(value=self._format_rate())
        self.pitch_label_var = tk.StringVar(value=self._format_pitch())
        self.subtitles_var = tk.BooleanVar(value=True)
        self.subtitle_size_var = tk.StringVar(value="Normal")
        self.subtitle_color_var = tk.StringVar(value="Blanco")
        self.music_enabled_var = tk.BooleanVar(value=False)
        self.music_path_var = tk.StringVar(value="")
        self.music_volume_var = tk.DoubleVar(value=DEFAULT_MUSIC_VOLUME_DB)
        self.volume_label_var = tk.StringVar(value=f"{DEFAULT_MUSIC_VOLUME_DB:.0f} dB")
        self.amf_var = tk.BooleanVar(value=True)
        self.open_preview_var = tk.BooleanVar(value=True)
        self.pause_phrase_var = tk.StringVar(value=f"{DEFAULT_PAUSE_PHRASES:.2f}")
        self.pause_scene_var = tk.StringVar(value=f"{DEFAULT_PAUSE_SCENES:.2f}")
        self.youtube_upload_var = tk.BooleanVar(value=False)
        self.youtube_privacy_var = tk.StringVar(value="Privado")
        self.youtube_status_var = tk.StringVar(value="—")
        self.info_var = tk.StringVar(value="")
        self.images_info_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Listo para crear tu vídeo.")

        # Autoguardado del borrador: cualquier cambio en estos campos lo reprograma.
        self._restoring = False
        self._draft_after: str | None = None
        self._draft_ready = False
        for _var in (
            self.title_var, self.aspect_var, self.profile_var, self.voice_var,
            self.subtitles_var, self.music_enabled_var, self.music_path_var,
            self.music_volume_var, self.amf_var, self.open_preview_var,
            self.pause_phrase_var, self.pause_scene_var,
            self.youtube_upload_var, self.youtube_privacy_var,
            self.rate_var, self.pitch_var,
            self.subtitle_size_var, self.subtitle_color_var,
        ):
            _var.trace_add("write", self._on_var_changed)

        self.image_paths: list[Path] = []
        self._drag_index: int | None = None
        self._job_queue: list[dict] = []
        self._thumbs: list[ImageTk.PhotoImage] = []
        self._logo_photo: ImageTk.PhotoImage | None = None
        self._queue: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._running = False
        self._uploading = False
        self._connecting_yt = False
        self._testing_voice = False
        self._yt_connected = False
        self._last_video: Path | None = None
        self._cancel_event = threading.Event()
        self._cancel_btn: tk.Widget | None = None
        self._header_frame: tk.Frame | None = None
        self._body_frame: tk.Frame | None = None
        # Fondo e tarjetas de cristal del tema aero
        self._wallpaper_src: Image.Image | None = None
        self._wallpaper_scaled: Image.Image | None = None
        self._wallpaper_photo: ImageTk.PhotoImage | None = None
        self._bg_label: tk.Label | None = None
        self._glass_cards: list[dict] = []
        self._wallpaper_after: str | None = None

        # Ayuda, vista previa y subida
        self._help_win: tk.Toplevel | None = None
        self._help_list: tk.Listbox | None = None
        self._help_text: tk.Text | None = None
        self._preview_win: tk.Toplevel | None = None
        self._preview_list: tk.Listbox | None = None
        self._preview_videos: list[Path] = []
        self._preview_current: Path | None = None
        self._preview_yt_url: str | None = None
        self._preview_photo: ImageTk.PhotoImage | None = None
        self._duration_cache: dict[str, float] = {}

        self.root.title(f"{APP_TITLE} · Creador de vídeos")
        self.root.configure(bg=COLORS["bg"])
        self._apply_window_icon()
        self._configure_style()
        self._build_ui()
        if not self._apply_saved_geometry():
            self._center_window(1080, 1010)
        self.root.minsize(1000, 900)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.report_callback_exception = self._on_tk_exception
        self.root.bind_all("<F1>", self._toggle_help)
        self._toggle_music_controls()
        self._update_info()
        self._update_youtube_status()
        self._rebuild_images()
        self.root.after(80, self._poll_queue)

        if not self._ffmpeg_ok:
            self._append_log(
                "[aviso] No se encontró ffmpeg/ffprobe en el PATH. Instálalos o colócalos junto a la app."
            )
        self._append_log("Aplicación lista. Escribe el título, la narración y añade tus imágenes o GIF.")
        self._append_log("Consejo: pulsa F1 (o el botón Ayuda) para ver la guía paso a paso.")
        self._restore_draft()
        self._draft_ready = True

    # ------------------------------------------------------------------ setup
    def _on_tk_exception(self, exc_type, exc_value, exc_tb) -> None:
        detail = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            self._append_log(f"[error interno] {exc_type.__name__}: {exc_value}")
        except Exception:  # noqa: BLE001
            pass
        try:
            messagebox.showerror(
                "Error inesperado",
                f"Ocurrió un error en la interfaz:\n\n{exc_value}\n\n"
                "Puedes seguir usando la app; si se repite, revisa el registro.",
                parent=self.root,
            )
        except Exception:  # noqa: BLE001
            pass

    def _apply_window_icon(self) -> None:
        for base in (bundle_dir(), data_dir()):
            icon = base / "assets" / "app_icon.ico"
            if icon.is_file():
                try:
                    self.root.iconbitmap(default=str(icon))
                except tk.TclError:
                    pass
                return

    def _load_profiles(self) -> list[str]:
        profiles_dir = self.base / "profiles"
        names = sorted(p.stem for p in profiles_dir.glob("*.json"))
        return names or ["generico"]

    @staticmethod
    def _check_ffmpeg() -> bool:
        return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

    # ------------------------------------------------------------ preferencias
    def _ui_settings_path(self) -> Path:
        return self.base / "cache" / "ui_settings.json"

    def _load_ui_settings(self) -> dict:
        try:
            data = json.loads(self._ui_settings_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _save_ui_settings(self, **updates) -> None:
        data = self._load_ui_settings()
        data.update(updates)
        path = self._ui_settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    def _apply_saved_geometry(self) -> bool:
        """Aplica el tamaño/posición guardados si siguen siendo válidos."""
        match = re.match(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$", self._saved_geometry)
        if not match:
            return False
        w, h, x, y = (int(v) for v in match.groups())
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        if w < 1000 or h < 900 or w > screen_w or h > screen_h:
            return False
        if x < -50 or y < -10 or x > screen_w - 200 or y > screen_h - 150:
            return False
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        return True

    # ---------------------------------------------------------------- borrador
    def _draft_path(self) -> Path:
        return self.base / "cache" / "draft.json"

    def _on_var_changed(self, *_args) -> None:
        if not self._restoring:
            self._schedule_draft_save()

    def _schedule_draft_save(self) -> None:
        if self._draft_after is not None:
            try:
                self.root.after_cancel(self._draft_after)
            except (tk.TclError, ValueError):
                pass
        try:
            self._draft_after = self.root.after(1500, self._save_draft)
        except tk.TclError:
            self._draft_after = None

    def _draft_snapshot(self) -> dict:
        try:
            narration = self.narration_text.get("1.0", "end-1c")
        except tk.TclError:
            narration = ""
        return {
            "saved_at": datetime.now().isoformat(timespec="seconds"),
            "title": self.title_var.get(),
            "narration": narration,
            "aspect": self.aspect_var.get(),
            "profile": self.profile_var.get(),
            "voice": self._current_voice_id(),
            "rate": round(self.rate_var.get(), 1),
            "pitch": round(self.pitch_var.get(), 1),
            "subtitles": bool(self.subtitles_var.get()),
            "subtitle_size": self.subtitle_size_var.get(),
            "subtitle_color": self.subtitle_color_var.get(),
            "music_enabled": bool(self.music_enabled_var.get()),
            "music_file": self.music_path_var.get(),
            "music_volume_db": round(float(self.music_volume_var.get()), 1),
            "amf": bool(self.amf_var.get()),
            "open_preview": bool(self.open_preview_var.get()),
            "pause_between_phrases": self.pause_phrase_var.get(),
            "pause_between_scenes": self.pause_scene_var.get(),
            "images": [str(p) for p in self.image_paths],
            "youtube_upload": bool(self.youtube_upload_var.get()),
            "youtube_privacy": self.youtube_privacy_var.get(),
        }

    def _save_draft(self) -> None:
        self._draft_after = None
        try:
            data = self._draft_snapshot()
        except tk.TclError:
            return
        has_content = bool(
            data["title"].strip() or data["narration"].strip() or data["images"]
        )
        path = self._draft_path()
        try:
            if not has_content:
                path.unlink(missing_ok=True)
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    def _restore_draft(self) -> None:
        try:
            data = json.loads(self._draft_path().read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return
        if not isinstance(data, dict):
            return
        self._restoring = True
        missing_images: list[str] = []
        try:
            if isinstance(data.get("title"), str):
                self.title_var.set(data["title"])
            if data.get("aspect") in ("16:9", "9:16"):
                self.aspect_var.set(data["aspect"])
            profile = str(data.get("profile") or "")
            if profile in self.profiles:
                self.profile_var.set(profile)
            self.subtitles_var.set(bool(data.get("subtitles", True)))
            if data.get("subtitle_size") in SUBTITLE_SIZE_MAP:
                self.subtitle_size_var.set(str(data["subtitle_size"]))
            if data.get("subtitle_color") in SUBTITLE_COLOR_MAP:
                self.subtitle_color_var.set(str(data["subtitle_color"]))
            narration = data.get("narration")
            if isinstance(narration, str) and narration:
                self.narration_text.insert("1.0", narration)
                self.narration_text.edit_modified(False)
            images = []
            for raw in data.get("images") or []:
                p = Path(str(raw))
                if p.is_file():
                    images.append(p)
                else:
                    missing_images.append(p.name)
            self.image_paths = images
            music = str(data.get("music_file") or "")
            if music and Path(music).is_file():
                self.music_path_var.set(music)
                self.music_enabled_var.set(bool(data.get("music_enabled")))
            try:
                self.music_volume_var.set(
                    float(data.get("music_volume_db", DEFAULT_MUSIC_VOLUME_DB))
                )
            except (TypeError, ValueError):
                pass
            self.volume_label_var.set(f"{self.music_volume_var.get():.0f} dB")
            self.amf_var.set(bool(data.get("amf", True)))
            self.open_preview_var.set(bool(data.get("open_preview", True)))
            for key, var in (
                ("pause_between_phrases", self.pause_phrase_var),
                ("pause_between_scenes", self.pause_scene_var),
            ):
                raw = data.get(key)
                if isinstance(raw, str) and raw.strip():
                    var.set(raw)
            self.youtube_upload_var.set(bool(data.get("youtube_upload")))
            privacy = str(data.get("youtube_privacy") or "")
            if privacy in PRIVACY_MAP:
                self.youtube_privacy_var.set(privacy)
        finally:
            self._restoring = False
        self._on_profile_changed()
        voice = str(data.get("voice") or "")
        if voice:
            self.voice_var.set(voices.voice_label(voice))
        try:
            self.rate_var.set(float(data.get("rate", self.rate_var.get())))
            self.pitch_var.set(float(data.get("pitch", self.pitch_var.get())))
            self._on_tune_changed()
        except (TypeError, ValueError):
            pass
        self._toggle_music_controls()
        self._rebuild_images()
        self._update_info()
        stamp = str(data.get("saved_at") or "")
        self._append_log(f"Borrador recuperado{f' ({stamp})' if stamp else ''}.")
        if missing_images:
            self._append_log(
                "[aviso] Imágenes del borrador no encontradas: "
                + ", ".join(missing_images[:5])
            )
        self.status_var.set("Borrador recuperado. Puedes «Nuevo proyecto» para empezar de cero.")

    def _has_project_content(self) -> bool:
        try:
            return bool(
                self.title_var.get().strip()
                or self._narration_text()
                or self.image_paths
                or self.music_path_var.get().strip()
            )
        except tk.TclError:
            return False

    def _new_project(self) -> None:
        if self._running:
            messagebox.showinfo(
                "Generación en curso",
                "Espera a que termine (o pulsa «Cancelar») antes de empezar otro proyecto.",
                parent=self.root,
            )
            return
        if self._has_project_content() and not messagebox.askokcancel(
            "Nuevo proyecto",
            "Se vaciarán el título, la narración, las imágenes y las opciones actuales.\n¿Continuar?",
            parent=self.root,
        ):
            return
        self._restoring = True
        try:
            self.title_var.set("")
            self.aspect_var.set("16:9")
            self.subtitles_var.set(True)
            self.subtitle_size_var.set("Normal")
            self.subtitle_color_var.set("Blanco")
            self.profile_var.set(self._default_profile)
            self.music_enabled_var.set(False)
            self.music_path_var.set("")
            self.music_volume_var.set(DEFAULT_MUSIC_VOLUME_DB)
            self.volume_label_var.set(f"{DEFAULT_MUSIC_VOLUME_DB:.0f} dB")
            self.amf_var.set(True)
            self.open_preview_var.set(True)
            self.pause_phrase_var.set(f"{DEFAULT_PAUSE_PHRASES:.2f}")
            self.pause_scene_var.set(f"{DEFAULT_PAUSE_SCENES:.2f}")
            self.youtube_upload_var.set(False)
            self.youtube_privacy_var.set("Privado")
            self.narration_text.delete("1.0", "end")
            self.narration_text.edit_modified(False)
            self.image_paths.clear()
        finally:
            self._restoring = False
        self._on_profile_changed()
        self._toggle_music_controls()
        self._rebuild_images()
        self._update_info()
        self._clear_log()
        self._job_queue.clear()
        self._update_queue_button()
        try:
            self._draft_path().unlink(missing_ok=True)
        except OSError:
            pass
        self.status_var.set("Nuevo proyecto.")
        self._append_log("Nuevo proyecto: campos vaciados.")
        try:
            self.title_entry.focus_set()
        except tk.TclError:
            pass

    def _persist_state(self) -> None:
        self._save_draft()
        try:
            self._save_ui_settings(geometry=self.root.geometry())
        except tk.TclError:
            pass

    # ------------------------------------------------------------------- tema

    def _toggle_theme(self) -> None:
        try:
            idx = THEME_ORDER.index(self.theme_name)
        except ValueError:
            idx = -1
        self._apply_theme(THEME_ORDER[(idx + 1) % len(THEME_ORDER)], rebuild=True)

    def _apply_theme(self, name: str, *, rebuild: bool = False) -> None:
        if name not in THEMES:
            name = "pixel"
        self.theme_name = name
        COLORS.clear()
        COLORS.update(THEMES[name])
        self._save_ui_settings(theme=name)
        if not rebuild:
            self.root.configure(bg=COLORS["bg"])
            return
        narration = ""
        log_text = ""
        selected_img = None
        progress_value = 0.0
        try:
            narration = self.narration_text.get("1.0", "end-1c")
            log_text = self.log_text.get("1.0", "end-1c")
            selected_img = self._selected_image_index()
            progress_value = float(self.progress.cget("value"))
        except (tk.TclError, ValueError):
            pass
        self._close_help()
        self._close_preview()
        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except tk.TclError:
                pass
        self.root.configure(bg=COLORS["bg"])
        self._configure_style()
        self._build_ui()
        if narration:
            self.narration_text.insert("1.0", narration)
            self.narration_text.edit_modified(False)
        self._clear_log()
        for line in log_text.splitlines():
            if line.strip():
                self._append_log(line)
        self._toggle_music_controls()
        self._rebuild_images(select_index=selected_img)
        self._update_youtube_status()
        if self._running:
            self.generate_btn.state(["disabled"])
            self.progress.configure(mode="determinate", value=progress_value)
            if self._cancel_btn is not None:
                self._cancel_btn.state(
                    ["disabled"] if self._cancel_event.is_set() else ["!disabled"]
                )
        self._append_log(f"Tema cambiado a {COLORS['label']}.")

    # -------------------------------------------------- fondo y cristal (aero)
    def _setup_wallpaper(self, body: tk.Frame) -> None:
        src = _theme_asset(WALLPAPER_NAME)
        if src is None:
            return
        try:
            self._wallpaper_src = Image.open(src).convert("RGB")
        except Exception:  # noqa: BLE001
            self._wallpaper_src = None
            return
        self._bg_label = tk.Label(body, bd=0, highlightthickness=0)
        self._bg_label.place(x=0, y=0, relwidth=1, relheight=1)
        self._bg_label.lower()
        body.bind("<Configure>", self._schedule_wallpaper, add="+")

    def _schedule_wallpaper(self, _event=None) -> None:
        if self._wallpaper_after is not None:
            try:
                self.root.after_cancel(self._wallpaper_after)
            except (tk.TclError, ValueError):
                pass
        self._wallpaper_after = self.root.after(120, self._refresh_wallpaper)

    def _refresh_wallpaper(self) -> None:
        self._wallpaper_after = None
        if self._bg_label is None or self._wallpaper_src is None or self._body_frame is None:
            return
        try:
            if not self._bg_label.winfo_exists():
                return
            w = self._body_frame.winfo_width()
            h = self._body_frame.winfo_height()
        except tk.TclError:
            return
        if w < 80 or h < 80:
            return
        img = ImageOps.fit(self._wallpaper_src, (w, h), Image.Resampling.LANCZOS)
        self._wallpaper_scaled = img
        self._wallpaper_photo = ImageTk.PhotoImage(img)
        self._bg_label.configure(image=self._wallpaper_photo)
        for info in self._glass_cards:
            self._update_glass(info)

    def _schedule_glass(self, info: dict) -> None:
        after = info.get("after")
        if after is not None:
            try:
                self.root.after_cancel(after)
            except (tk.TclError, ValueError):
                pass
        info["after"] = self.root.after(60, lambda: self._update_glass(info))

    def _glass_image(self, x: int, y: int, w: int, h: int) -> Image.Image:
        """Vidrio simulado: el fondo de detrás, difuminado y teñido, con brillo."""
        if self._wallpaper_scaled is not None:
            wp = self._wallpaper_scaled
            x = max(0, min(x, max(0, wp.width - w)))
            y = max(0, min(y, max(0, wp.height - h)))
            crop = wp.crop((x, y, x + w, y + h))
            crop = crop.filter(ImageFilter.GaussianBlur(16))
        else:
            crop = Image.new("RGB", (w, h), _hex_rgb(COLORS["header"]))
        card_rgb = _hex_rgb(COLORS["card"])
        glass = Image.alpha_composite(
            crop.convert("RGBA"), Image.new("RGBA", (w, h), (*card_rgb, 150))
        )
        # Brillo superior (efecto laca) y sombra inferior sutil.
        gloss = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(gloss)
        top_h = max(10, min(h // 2, 56))
        for i in range(top_h):
            alpha = int(120 * (1 - i / top_h) ** 1.8)
            draw.line([(0, i), (w, i)], fill=(255, 255, 255, alpha))
        bottom_h = max(6, min(h // 5, 24))
        for i in range(bottom_h):
            alpha = int(38 * (i / bottom_h) ** 2)
            draw.line([(0, h - 1 - i), (w, h - 1 - i)], fill=(20, 60, 100, alpha))
        glass = Image.alpha_composite(glass, gloss)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=18, fill=255)
        glass.putalpha(mask)
        return glass

    def _update_glass(self, info: dict) -> None:
        info["after"] = None
        canvas = info.get("canvas")
        holder = info.get("holder")
        window = info.get("window")
        if canvas is None or holder is None or window is None:
            return
        try:
            if not canvas.winfo_exists():
                return
            w = canvas.winfo_width()
            h = canvas.winfo_height()
        except tk.TclError:
            return
        if w < 60 or h < 30:
            return
        x = y = 0
        if self._body_frame is not None:
            try:
                x = canvas.winfo_rootx() - self._body_frame.winfo_rootx()
                y = canvas.winfo_rooty() - self._body_frame.winfo_rooty()
            except tk.TclError:
                x = y = 0
        photo = ImageTk.PhotoImage(self._glass_image(x, y, w, h))
        info["photo"] = photo
        canvas.delete("glass")
        canvas.create_image(0, 0, anchor="nw", image=photo, tags="glass")
        canvas.tag_lower("glass")
        self._rounded_outline(
            canvas, 1, 1, w - 1, h - 1, 18, color=COLORS["border"], width=2, tags="glass"
        )
        canvas.create_line(
            20, 1, w - 20, 1, fill="#FFFFFF", width=1, tags="glass",
        )

    # ------------------------------------------------------------------- voz
    def _profile_data(self, profile_name: str) -> dict:
        path = self.base / "profiles" / f"{profile_name}.json"
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            return loaded if isinstance(loaded, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _profile_voice(self, profile_name: str | None = None) -> str:
        profile = self._profile_data(profile_name or self.profile_var.get())
        voice = str(profile.get("voice") or "").strip()
        return voice or voices.DEFAULT_VOICE

    def _profile_voice_label(self, profile_name: str | None = None) -> str:
        return voices.voice_label(self._profile_voice(profile_name))

    def _voice_choices(self) -> list[str]:
        return voices.voice_labels(self._profile_voice())

    def _current_voice_id(self) -> str:
        return voices.voice_id(self.voice_var.get(), fallback=self._profile_voice())

    @staticmethod
    def _parse_rate(value) -> int:
        match = re.match(r"^([+-]?\d+)%$", str(value or "").strip())
        return int(match.group(1)) if match else -4

    @staticmethod
    def _parse_pitch(value) -> int:
        match = re.match(r"^([+-]?\d+)Hz$", str(value or "").strip(), re.IGNORECASE)
        return int(match.group(1)) if match else -2

    def _format_rate(self) -> str:
        return f"{int(round(self.rate_var.get())):+d}%"

    def _format_pitch(self) -> str:
        return f"{int(round(self.pitch_var.get())):+d} Hz"

    def _current_rate(self) -> str:
        return f"{int(round(self.rate_var.get())):+d}%"

    def _current_pitch(self) -> str:
        return f"{int(round(self.pitch_var.get())):+d}Hz"

    def _on_tune_changed(self, _value=None) -> None:
        try:
            self.rate_label_var.set(self._format_rate())
            self.pitch_label_var.set(self._format_pitch())
        except tk.TclError:
            pass

    def _on_profile_changed(self, _event=None) -> None:
        current = self._profile_voice()
        try:
            self.voice_combo.configure(values=voices.voice_labels(current))
        except (AttributeError, tk.TclError):
            pass
        self.voice_var.set(voices.voice_label(current))
        profile = self._profile_data(self.profile_var.get())
        try:
            self.rate_var.set(self._parse_rate(profile.get("rate")))
            self.pitch_var.set(self._parse_pitch(profile.get("pitch")))
            self._on_tune_changed()
        except tk.TclError:
            pass

    def _test_voice(self) -> None:
        if self._testing_voice:
            return
        voice_id = self._current_voice_id()
        rate = self._current_rate()
        pitch = self._current_pitch()
        self._testing_voice = True
        try:
            self.voice_test_btn.state(["disabled"])
            self.voice_test_btn.configure(text="Probando…")
        except (AttributeError, tk.TclError):
            pass
        self._append_log(f"Voz: generando muestra con {voice_id}…")
        self.status_var.set("Probando la voz seleccionada…")
        threading.Thread(
            target=self._run_voice_test, args=(voice_id, rate, pitch), daemon=True
        ).start()

    def _run_voice_test(self, voice_id: str, rate: str, pitch: str) -> None:
        sample = (
            "Hola. Esta es una muestra de la voz seleccionada. "
            "Así sonará la narración de tu vídeo."
        )
        tmp = Path(tempfile.gettempdir()) / "videofactory_voice_test"
        mp3 = tmp / "muestra.mp3"
        wav = tmp / "muestra.wav"
        try:
            import edge_tts

            async def synth() -> None:
                communicate = edge_tts.Communicate(
                    sample, voice=voice_id, rate=rate, pitch=pitch
                )
                await communicate.save(str(mp3))

            tmp.mkdir(parents=True, exist_ok=True)
            asyncio.run(synth())
            if not mp3.is_file() or mp3.stat().st_size == 0:
                raise RuntimeError("la síntesis no devolvió audio")
            ffmpeg = shutil.which("ffmpeg")
            if ffmpeg:
                subprocess.run(
                    [
                        ffmpeg, "-y", "-loglevel", "error", "-i", str(mp3),
                        "-ar", "24000", "-ac", "1", str(wav),
                    ],
                    check=True, timeout=60, creationflags=_NO_WINDOW,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            clip = wav if wav.is_file() else mp3
            if sys.platform.startswith("win"):
                import winsound

                if wav.is_file():
                    winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_ASYNC)
                else:
                    os.startfile(str(mp3))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["afplay", str(clip)])
            else:
                subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(clip)])
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("voice_error", f"{type(exc).__name__}: {exc}"))
        else:
            self._queue.put(("voice_ok", voice_id))

    def _finish_voice_test(self) -> None:
        self._testing_voice = False
        try:
            self.voice_test_btn.state(["!disabled"])
            self.voice_test_btn.configure(text="Probar voz")
        except (AttributeError, tk.TclError):
            pass

    def _on_voice_ok(self, voice_id: str) -> None:
        self._finish_voice_test()
        self._append_log(f"Voz: muestra reproducida ({voice_id}).")
        self.status_var.set("Muestra de voz reproducida.")

    def _on_voice_error(self, message: str) -> None:
        self._finish_voice_test()
        self._append_log(f"[aviso] No se pudo probar la voz: {message}")
        self.status_var.set("No se pudo probar la voz · revisa internet/registro")

    # ------------------------------------------------------------------ limpiar
    def _clear_data(self) -> None:
        self.title_var.set("")
        self.aspect_var.set("16:9")
        self.subtitles_var.set(True)
        self.subtitle_size_var.set("Normal")
        self.subtitle_color_var.set("Blanco")
        self.profile_var.set(self._default_profile)
        self._on_profile_changed()
        self._append_log("Datos del vídeo limpiados (título, formato, subtítulos y perfil por defecto).")
        try:
            self.title_entry.focus_set()
        except tk.TclError:
            pass

    def _clear_narration(self) -> None:
        if not self._narration_text():
            return
        self.narration_text.delete("1.0", "end")
        self.narration_text.edit_modified(False)
        self._update_info()
        self._append_log("Narración limpiada (Ctrl+Z dentro del texto permite recuperarla).")
        try:
            self.narration_text.focus_set()
        except tk.TclError:
            pass

    def _clear_images(self) -> None:
        if not self.image_paths:
            return
        count = len(self.image_paths)
        self.image_paths.clear()
        self._rebuild_images()
        self._append_log(f"Imágenes quitadas de la lista ({count}). Los archivos originales no se tocan.")

    def _reset_options(self) -> None:
        self.music_enabled_var.set(False)
        self.music_path_var.set("")
        self.music_volume_var.set(DEFAULT_MUSIC_VOLUME_DB)
        self.volume_label_var.set(f"{DEFAULT_MUSIC_VOLUME_DB:.0f} dB")
        self.amf_var.set(True)
        self.open_preview_var.set(True)
        self.pause_phrase_var.set(f"{DEFAULT_PAUSE_PHRASES:.2f}")
        self.pause_scene_var.set(f"{DEFAULT_PAUSE_SCENES:.2f}")
        self._on_profile_changed()
        self._toggle_music_controls()
        self._append_log("Opciones restablecidas por defecto.")

    def _reset_youtube(self) -> None:
        self.youtube_upload_var.set(False)
        self.youtube_privacy_var.set("Privado")
        self._append_log("YouTube: opciones restablecidas (la conexión de cuenta no se toca).")

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        c = COLORS
        ui = UI_FAMILY
        mono = MONO_FAMILY
        # En los temas aero/cristal los títulos y botones usan otra tipografía.
        if self.theme_name == "aero":
            chrome = "Bahnschrift"
        elif self.theme_name == "crystal":
            chrome = "Bahnschrift"
        else:
            chrome = mono
        try:
            self.root.option_add("*TCombobox*Listbox.background", c["input_bg"])
            self.root.option_add("*TCombobox*Listbox.foreground", c["input_fg"])
            self.root.option_add("*TCombobox*Listbox.selectBackground", c["select_bg"])
            self.root.option_add("*TCombobox*Listbox.selectForeground", c["select_fg"])
            self.root.option_add("*TCombobox*Listbox.font", (ui, 10))
        except tk.TclError:
            pass

        style.configure(".", background=c["card"], foreground=c["ink"], font=(ui, 10))
        style.configure("App.TFrame", background=c["bg"])
        style.configure("Card.TFrame", background=c["card"])
        style.configure("Header.TFrame", background=c["header"])
        style.configure(
            "HeaderTitle.TLabel", background=c["header"], foreground=c["title"],
            font=(chrome, 20, "bold"),
        )
        style.configure(
            "HeaderSub.TLabel", background=c["header"], foreground=c["header_sub"],
            font=(ui, 9),
        )
        style.configure(
            "HeaderBadge.TLabel", background=c["badge_bg"], foreground=c["badge_fg"],
            font=(chrome, 8, "bold"), padding=(6, 2),
        )
        style.configure("Card.TLabel", background=c["card"], foreground=c["ink"])
        style.configure("TLabel", background=c["card"], foreground=c["ink"], font=(ui, 10))
        style.configure(
            "Muted.TLabel", background=c["card"], foreground=c["muted"], font=(ui, 9),
        )
        style.configure(
            "Info.TLabel", background=c["card"], foreground=c["info_fg"],
            font=(ui, 9, "bold"),
        )
        style.configure(
            "Status.TLabel", background=c["bg"], foreground=c["ink"],
            font=(ui, 9, "bold"),
        )
        style.configure(
            "Card.TLabelframe", background=c["card"], bordercolor=c["border"],
            relief="solid", borderwidth=2,
        )
        style.configure(
            "Card.TLabelframe.Label", background=c["card"], foreground=c["ink"],
            font=(mono, 10, "bold"),
        )

        for name in ("TCheckbutton", "TRadiobutton"):
            style.configure(
                name, background=c["card"], foreground=c["ink"], font=(ui, 10),
                focuscolor=c["card"], indicatorbackground=c["input_bg"],
                indicatorforeground=c["accent"], upperbordercolor=c["border"],
                lowerbordercolor=c["border"], bordercolor=c["border"],
            )
            style.map(
                name,
                background=[("active", c["card"])],
                foreground=[("disabled", c["disabled_fg"]), ("!disabled", c["ink"])],
                indicatorbackground=[("selected", c["accent"]), ("!selected", c["input_bg"])],
            )

        style.configure(
            "TEntry", fieldbackground=c["input_bg"], foreground=c["input_fg"],
            insertcolor=c["input_fg"], bordercolor=c["border"], lightcolor=c["border"],
            darkcolor=c["border"], borderwidth=2, relief="solid", padding=5,
        )
        style.map(
            "TEntry",
            fieldbackground=[("readonly", c["readonly_bg"]), ("disabled", c["readonly_bg"])],
            foreground=[("disabled", c["disabled_fg"])],
            bordercolor=[("focus", c["accent"])],
        )
        style.configure(
            "TCombobox", fieldbackground=c["input_bg"], background=c["secondary_bg"],
            foreground=c["input_fg"], arrowcolor=c["ink"], bordercolor=c["border"],
            lightcolor=c["border"], darkcolor=c["border"], borderwidth=2,
            relief="solid", padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", c["input_bg"]), ("disabled", c["readonly_bg"])],
            foreground=[("readonly", c["input_fg"]), ("disabled", c["disabled_fg"])],
            selectbackground=[("readonly", c["input_bg"])],
            selectforeground=[("readonly", c["input_fg"])],
            bordercolor=[("focus", c["accent"])],
        )

        def button_style(name, bg, fg, hover, border, *, font, padding, borderwidth=2):
            # En aero se simula el bisel brillante de los botones de 2008.
            if self.theme_name == "aero":
                light, dark = "#FFFFFF", "#7FA9C9"
            else:
                light = dark = border
            style.configure(
                name, background=bg, foreground=fg, bordercolor=border,
                lightcolor=light, darkcolor=dark, relief="solid",
                borderwidth=borderwidth, font=font, padding=padding, focuscolor=bg,
                anchor="center",
            )
            disabled_bg = c["accent_disabled"] if bg == c["accent"] else c["readonly_bg"]
            disabled_fg = c["accent_disabled_fg"] if bg == c["accent"] else c["disabled_fg"]
            style.map(
                name,
                background=[("disabled", disabled_bg), ("pressed", hover), ("active", hover)],
                foreground=[("disabled", disabled_fg)],
                bordercolor=[("disabled", c["border_soft"])],
                lightcolor=[("disabled", c["border_soft"])],
                darkcolor=[("disabled", c["border_soft"])],
            )

        button_style(
            "Accent.TButton", c["accent"], c["accent_fg"], c["accent_hover"], c["border"],
            font=(chrome, 11, "bold"), padding=(22, 12),
        )
        button_style(
            "Secondary.TButton", c["secondary_bg"], c["secondary_fg"], c["secondary_hover"],
            c["secondary_border"], font=(ui, 10, "bold"), padding=(14, 7),
        )
        button_style(
            "Small.TButton", c["secondary_bg"], c["secondary_fg"], c["secondary_hover"],
            c["secondary_border"], font=(ui, 9), padding=(9, 4), borderwidth=1,
        )
        button_style(
            "Header.TButton", c["header_btn_bg"], c["header_btn_fg"], c["header_btn_hover"],
            c["header_btn_border"], font=(chrome, 9, "bold"), padding=(12, 7),
        )
        button_style(
            "Clear.TButton", c["card"], c["muted"], c["clear_hover_bg"], c["border_soft"],
            font=(ui, 8), padding=(8, 2), borderwidth=1,
        )
        style.map(
            "Clear.TButton",
            foreground=[
                ("active", c["clear_hover_fg"]), ("pressed", c["clear_hover_fg"]),
                ("disabled", c["disabled_fg"]),
            ],
            background=[
                ("active", c["clear_hover_bg"]), ("pressed", c["clear_hover_bg"]),
                ("disabled", c["card"]),
            ],
        )

        style.configure(
            "Horizontal.TProgressbar", troughcolor=c["trough"], background=c["accent"],
            bordercolor=c["border"], lightcolor=c["accent"], darkcolor=c["accent"],
            thickness=12,
        )
        style.configure(
            "Images.Treeview", background=c["input_bg"], fieldbackground=c["input_bg"],
            foreground=c["input_fg"], rowheight=46, font=(ui, 10),
            bordercolor=c["border"], borderwidth=2, relief="solid",
        )
        style.map(
            "Images.Treeview",
            background=[("selected", c["select_bg"])],
            foreground=[("selected", c["select_fg"])],
        )
        for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            style.configure(
                name, background=c["secondary_bg"], troughcolor=c["bg"],
                bordercolor=c["border_soft"], arrowcolor=c["ink"],
                lightcolor=c["secondary_bg"], darkcolor=c["secondary_bg"],
            )
            style.map(name, background=[("active", c["secondary_hover"])])
        style.configure(
            "TScale", background=c["accent"], troughcolor=c["trough"],
            bordercolor=c["border"], lightcolor=c["accent"], darkcolor=c["accent"],
        )

    def _center_window(self, width: int, height: int) -> None:
        self.root.update_idletasks()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(width, max(900, screen_w - 40))
        height = min(height, max(700, screen_h - 70))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2 - 16)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = self.root
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1)

        self._build_header()

        body = tk.Frame(root, bg=COLORS["bg"])
        body.grid(row=1, column=0, sticky="nsew", padx=16, pady=(6, 6))
        body.grid_columnconfigure(0, weight=1)
        # La narración nunca se encoge (su fila no tiene peso); el registro absorbe
        # el espacio sobrante o la falta de altura al reducir la ventana.
        body.grid_rowconfigure(1, weight=0)
        body.grid_rowconfigure(6, weight=1)
        self._body_frame = body
        self._glass_cards = []
        self._bg_label = None
        if self.theme_name == "aero":
            self._setup_wallpaper(body)

        self._build_data_section(body)
        self._build_narration_section(body)
        self._build_images_section(body)
        self._build_options_section(body)
        self._build_youtube_section(body)
        self._build_actions_section(body)
        self._build_log_section(body)

    def _theme_button_text(self) -> str:
        try:
            idx = THEME_ORDER.index(self.theme_name)
        except ValueError:
            idx = -1
        nxt = THEME_ORDER[(idx + 1) % len(THEME_ORDER)]
        return {
            "pixel": "Modo claro", "crt": "Modo oscuro",
            "crystal": "Modo cristal", "aero": "Modo Aero",
        }[nxt]

    def _heading_font(self, size: int, weight: str = "bold") -> tuple:
        """Fuente de títulos: decorativa en aero/cristal y mono en el resto.

        La fuente D3 Globalism es de display: se usa solo en títulos grandes y
        sin acentos; para el resto del tema aero se usa Bahnschrift.
        """
        if self.theme_name == "aero":
            family = DISPLAY_FAMILY if size >= 14 else "Bahnschrift"
            return (family, size, weight)
        family = "Bahnschrift" if self.theme_name == "crystal" else MONO_FAMILY
        return (family, size, weight)

    def _load_logo(self, size: int = 36) -> ImageTk.PhotoImage | None:
        for base in (bundle_dir(), data_dir()):
            icon = base / "assets" / "app_icon.ico"
            if icon.is_file():
                try:
                    with Image.open(icon) as opened:
                        image = opened.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
                    return ImageTk.PhotoImage(image)
                except Exception:  # noqa: BLE001
                    return None
        return None

    def _build_header(self) -> None:
        c = COLORS
        aero = self.theme_name == "aero"
        header = tk.Frame(self.root, bg=c["header"])
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)
        self._header_frame = header

        top_row = 0
        if aero:
            # Brillo superior tipo «cristal» de Windows Vista/7.
            tk.Frame(header, bg="#5FA4D8", height=4).grid(
                row=0, column=0, columnspan=3, sticky="ew"
            )
            tk.Frame(header, bg="#C6E4F8", height=1).grid(
                row=1, column=0, columnspan=3, sticky="ew"
            )
            top_row = 2
        header.grid_rowconfigure(top_row, weight=1)
        pad = (2, 2) if aero else (5, 4)

        left = tk.Frame(header, bg=c["header"])
        left.grid(row=top_row, column=0, sticky="w", padx=(20, 10), pady=pad)
        self._logo_photo = self._load_logo(34)
        if self._logo_photo is not None:
            tk.Label(left, image=self._logo_photo, bg=c["header"], bd=0).grid(
                row=0, column=0, rowspan=2, sticky="w", padx=(0, 12)
            )
        title_wrap = tk.Frame(left, bg=c["header"])
        title_wrap.grid(row=0, column=1, rowspan=2, sticky="w")
        line = tk.Frame(title_wrap, bg=c["header"])
        line.pack(anchor="w")
        tk.Label(
            line, text=APP_TITLE, bg=c["header"], fg=c["title"],
            font=self._heading_font(20),
        ).pack(side="left")
        tk.Label(
            line, text=f" v{APP_VERSION} ", bg=c["badge_bg"], fg=c["badge_fg"],
            font=self._heading_font(8),
        ).pack(side="left", padx=(10, 0), pady=(6, 0))
        tk.Label(
            title_wrap, text="CREADOR DE VÍDEOS · TEXTO + IMÁGENES → MP4",
            bg=c["header"], fg=c["header_sub"], font=(MONO_FAMILY, 8),
        ).pack(anchor="w", pady=(1, 0))

        buttons = tk.Frame(header, bg=c["header"])
        buttons.grid(row=top_row, column=2, sticky="e", padx=(10, 18), pady=(4 if aero else 7))
        if aero:
            btn_kw = dict(variant="header", font=(UI_FAMILY, 9, "bold"), padx=14, pady=6)
            GlassButton(buttons, "Nuevo", self._new_project, **btn_kw).pack(
                side="left", padx=(0, 8)
            )
            self.theme_btn = GlassButton(
                buttons, self._theme_button_text(), self._toggle_theme, **btn_kw
            )
            self.theme_btn.pack(side="left", padx=(0, 8))
            GlassButton(buttons, "Mis vídeos", self._open_preview, **btn_kw).pack(
                side="left", padx=(0, 8)
            )
            GlassButton(buttons, "Ayuda · F1", self._open_help, **btn_kw).pack(side="left")
        else:
            ttk.Button(
                buttons, text="Nuevo", style="Header.TButton", command=self._new_project,
            ).pack(side="left", padx=(0, 8))
            self.theme_btn = ttk.Button(
                buttons, text=self._theme_button_text(), style="Header.TButton",
                command=self._toggle_theme,
            )
            self.theme_btn.pack(side="left", padx=(0, 8))
            ttk.Button(
                buttons, text="Mis vídeos", style="Header.TButton", command=self._open_preview,
            ).pack(side="left", padx=(0, 8))
            ttk.Button(
                buttons, text="Ayuda · F1", style="Header.TButton", command=self._open_help,
            ).pack(side="left")

        tk.Frame(header, bg=c["header_border"], height=2).grid(
            row=top_row + 1, column=0, columnspan=3, sticky="ew"
        )

    # --------------------------------------------------------- tarjetas
    @staticmethod
    def _rounded_rect(
        canvas: tk.Canvas,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        r: float,
        *,
        fill: str,
        outline: str,
        width: int = 2,
        tags: str = "bgshape",
    ) -> None:
        """Dibuja un rectángulo redondeado (relleno + borde) en un Canvas."""
        # Relleno: 4 esquinas + 2 rectángulos centrales.
        canvas.create_oval(x1, y1, x1 + 2 * r, y1 + 2 * r, fill=fill, outline="", tags=tags)
        canvas.create_oval(x2 - 2 * r, y1, x2, y1 + 2 * r, fill=fill, outline="", tags=tags)
        canvas.create_oval(x1, y2 - 2 * r, x1 + 2 * r, y2, fill=fill, outline="", tags=tags)
        canvas.create_oval(x2 - 2 * r, y2 - 2 * r, x2, y2, fill=fill, outline="", tags=tags)
        canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="", tags=tags)
        canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline="", tags=tags)
        # Borde: 4 arcos + 4 líneas.
        for a in (
            (x1, y1, x1 + 2 * r, y1 + 2 * r, 90),
            (x2 - 2 * r, y1, x2, y1 + 2 * r, 0),
            (x2 - 2 * r, y2 - 2 * r, x2, y2, 270),
            (x1, y2 - 2 * r, x1 + 2 * r, y2, 180),
        ):
            canvas.create_arc(
                *a[:4], start=a[4], extent=90, style="arc",
                outline=outline, width=width, tags=tags,
            )
        canvas.create_line(x1 + r, y1, x2 - r, y1, fill=outline, width=width, tags=tags)
        canvas.create_line(x1 + r, y2, x2 - r, y2, fill=outline, width=width, tags=tags)
        canvas.create_line(x1, y1 + r, x1, y2 - r, fill=outline, width=width, tags=tags)
        canvas.create_line(x2, y1 + r, x2, y2 - r, fill=outline, width=width, tags=tags)

    @staticmethod
    def _rounded_outline(
        canvas: tk.Canvas,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        r: float,
        *,
        color: str,
        width: int = 2,
        tags: str = "bgshape",
    ) -> None:
        """Dibuja solo el borde redondeado (sin relleno) en un Canvas."""
        for a in (
            (x1, y1, x1 + 2 * r, y1 + 2 * r, 90),
            (x2 - 2 * r, y1, x2, y1 + 2 * r, 0),
            (x2 - 2 * r, y2 - 2 * r, x2, y2, 270),
            (x1, y2 - 2 * r, x1 + 2 * r, y2, 180),
        ):
            canvas.create_arc(
                *a[:4], start=a[4], extent=90, style="arc",
                outline=color, width=width, tags=tags,
            )
        canvas.create_line(x1 + r, y1, x2 - r, y1, fill=color, width=width, tags=tags)
        canvas.create_line(x1 + r, y2, x2 - r, y2, fill=color, width=width, tags=tags)
        canvas.create_line(x1, y1 + r, x1, y2 - r, fill=color, width=width, tags=tags)
        canvas.create_line(x2, y1 + r, x2, y2 - r, fill=color, width=width, tags=tags)

    def _card(
        self,
        parent: tk.Frame,
        title: str,
        row: int,
        *,
        clear_command=None,
        clear_text: str = "Limpiar",
        expand: bool = False,
        stretch_col: bool = True,
    ) -> tk.Frame:
        """Tarjeta con borde, título y botón opcional de limpiar.

        En el tema «crystal» el borde es redondeado: se dibuja en un Canvas y el
        contenido real vive en un Frame colocado encima.
        """
        c = COLORS
        rounded = self.theme_name in ("crystal", "aero")
        if rounded:
            card: tk.Widget = tk.Canvas(parent, bg=c["bg"], highlightthickness=0, bd=0)
        else:
            card = tk.Frame(
                parent, bg=c["card"], highlightbackground=c["border"],
                highlightthickness=2, bd=0,
            )
        card.grid(row=row, column=0, sticky="nsew" if expand else "ew", pady=(0, 4))
        if not rounded:
            card.grid_columnconfigure(0, weight=1)
            if expand:
                card.grid_rowconfigure(1, weight=1)

        holder = card
        if rounded:
            holder = tk.Frame(card, bg=c["card"])
            window = card.create_window(12, 5, anchor="nw", window=holder)
            holder.grid_columnconfigure(0, weight=1)
            if expand:
                holder.grid_rowconfigure(1, weight=1)

        head = tk.Frame(holder, bg=c["card"])
        head.grid(row=0, column=0, sticky="ew", padx=(12, 8), pady=(3, 0))
        head.grid_columnconfigure(1, weight=1)
        tk.Label(
            head, text=title, bg=c["card"], fg=c["ink"],
            font=self._heading_font(10), anchor="w",
        ).grid(row=0, column=0, sticky="w")
        if clear_command is not None:
            ttk.Button(
                head, text=clear_text, style="Clear.TButton", command=clear_command,
            ).grid(row=0, column=2, sticky="e")

        content = tk.Frame(holder, bg=c["card"])
        content.grid(row=1, column=0, sticky="nsew", padx=12, pady=(1, 4))
        if stretch_col:
            content.grid_columnconfigure(1, weight=1)
        if expand:
            content.grid_rowconfigure(0, weight=1)

        if rounded:
            def redraw(_event=None) -> None:
                w = card.winfo_width()
                h = card.winfo_height()
                if w < 60 or h < 40:
                    return
                card.delete("bgshape")
                self._rounded_rect(
                    card, 1, 1, w - 1, h - 1, 16, fill=c["card"], outline=c["border"],
                )
                card.tag_lower("bgshape")
                cur_w = float(card.itemcget(window, "width") or 0)
                if abs(cur_w - (w - 24)) > 0.5:
                    card.itemconfigure(window, width=w - 24)
                if expand:
                    target = max(holder.winfo_reqheight(), h - 10)
                    cur_h = float(card.itemcget(window, "height") or 0)
                    if abs(cur_h - target) > 0.5:
                        card.itemconfigure(window, height=target)

            def fit(_event=None) -> None:
                want = holder.winfo_reqheight() + 10
                if card.winfo_reqheight() != want:
                    card.configure(height=want)

            holder.bind("<Configure>", fit)
            if self.theme_name == "aero":
                info = {"canvas": card, "holder": holder, "window": window, "after": None}
                self._glass_cards.append(info)
                card.bind("<Configure>", lambda _e, info=info: self._schedule_glass(info))
            else:
                card.bind("<Configure>", redraw)
        return content

    def _build_data_section(self, body: tk.Frame) -> None:
        frame = self._card(body, "01 · DATOS DEL VÍDEO", 0, clear_command=self._clear_data)

        ttk.Label(frame, text="Título").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 7))
        self.title_entry = ttk.Entry(frame, textvariable=self.title_var, font=(UI_FAMILY, 11))
        self.title_entry.grid(row=0, column=1, columnspan=4, sticky="ew", pady=(0, 7))

        ttk.Label(frame, text="Formato").grid(row=1, column=0, sticky="w", padx=(0, 10))
        fmt = tk.Frame(frame, bg=COLORS["card"])
        fmt.grid(row=1, column=1, sticky="w")
        ttk.Radiobutton(
            fmt, text="Horizontal 16:9 · 1920×1080", variable=self.aspect_var, value="16:9",
        ).pack(side="left")
        ttk.Radiobutton(
            fmt, text="Short vertical 9:16 · 1080×1920", variable=self.aspect_var, value="9:16",
        ).pack(side="left", padx=(14, 0))
        ttk.Checkbutton(
            fmt, text="Subtítulos quemados", variable=self.subtitles_var,
        ).pack(side="left", padx=(18, 0))

        ttk.Label(frame, text="Perfil").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=(7, 0))
        self.profile_combo = ttk.Combobox(
            frame, textvariable=self.profile_var, values=self.profiles,
            state="readonly", width=16,
        )
        self.profile_combo.grid(row=2, column=1, sticky="w", pady=(7, 0))
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_profile_changed)
        ttk.Label(
            frame, text=f"Perfil «{self._default_profile}» por defecto · se editan en profiles/*.json",
            style="Muted.TLabel",
        ).grid(row=2, column=2, columnspan=3, sticky="w", padx=(10, 0), pady=(7, 0))

        ttk.Label(
            frame, text="Subtítulos",
        ).grid(row=3, column=0, sticky="w", padx=(0, 10), pady=(7, 0))
        subs_row = tk.Frame(frame, bg=COLORS["card"])
        subs_row.grid(row=3, column=1, columnspan=4, sticky="w", pady=(7, 0))
        ttk.Label(subs_row, text="Tamaño").pack(side="left")
        self.subtitle_size_combo = ttk.Combobox(
            subs_row, textvariable=self.subtitle_size_var,
            values=list(SUBTITLE_SIZE_MAP), state="readonly", width=9,
        )
        self.subtitle_size_combo.pack(side="left", padx=(4, 14))
        ttk.Label(subs_row, text="Color").pack(side="left")
        self.subtitle_color_combo = ttk.Combobox(
            subs_row, textvariable=self.subtitle_color_var,
            values=list(SUBTITLE_COLOR_MAP), state="readonly", width=9,
        )
        self.subtitle_color_combo.pack(side="left", padx=(4, 0))
        ttk.Label(
            subs_row, text="(solo si los subtítulos están quemados)", style="Muted.TLabel",
        ).pack(side="left", padx=(14, 0))

    def _build_narration_section(self, body: tk.Frame) -> None:
        frame = self._card(
            body, "02 · NARRACIÓN", 1,
            clear_command=self._clear_narration, expand=True,
            stretch_col=False,
        )
        frame.grid_columnconfigure(0, weight=1)

        text_wrap = tk.Frame(frame, bg=COLORS["card"])
        text_wrap.grid(row=0, column=0, columnspan=2, sticky="nsew")
        text_wrap.grid_columnconfigure(0, weight=1)
        text_wrap.grid_rowconfigure(0, weight=1)

        self.narration_text = tk.Text(
            text_wrap, height=3, wrap="word", relief="flat", font=(UI_FAMILY, 10),
            highlightthickness=2, highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"], bg=COLORS["input_bg"], fg=COLORS["input_fg"],
            insertbackground=COLORS["input_fg"], selectbackground=COLORS["select_text"],
            selectforeground=COLORS["input_fg"], padx=10, pady=8, undo=True,
        )
        self.narration_text.grid(row=0, column=0, sticky="nsew")
        narration_scroll = ttk.Scrollbar(
            text_wrap, orient="vertical", command=self.narration_text.yview
        )
        narration_scroll.grid(row=0, column=1, sticky="ns")
        self.narration_text.configure(yscrollcommand=narration_scroll.set)
        self.narration_text.bind("<<Modified>>", self._on_narration_modified)

        ttk.Label(
            frame,
            text="Separa las escenas con una línea en blanco. Si escribes un solo bloque, agrupo las frases de 2 en 2.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        controls = tk.Frame(frame, bg=COLORS["card"])
        controls.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(7, 0))
        controls.grid_columnconfigure(4, weight=1)
        ttk.Label(controls, text="VOZ", font=self._heading_font(9)).grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        self.voice_combo = ttk.Combobox(
            controls, textvariable=self.voice_var, values=self._voice_choices(),
            state="readonly", width=33,
        )
        self.voice_combo.grid(row=0, column=1, sticky="w")
        self.voice_test_btn = ttk.Button(
            controls, text="Probar voz", style="Small.TButton", command=self._test_voice,
        )
        self.voice_test_btn.grid(row=0, column=2, sticky="w", padx=(8, 0))
        ttk.Label(controls, textvariable=self.info_var, style="Info.TLabel").grid(
            row=0, column=4, sticky="e"
        )

        tune = tk.Frame(frame, bg=COLORS["card"])
        tune.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Label(tune, text="VELOCIDAD", font=self._heading_font(9)).pack(side="left")
        self.rate_scale = ttk.Scale(
            tune, from_=-25, to=25, variable=self.rate_var,
            command=self._on_tune_changed, length=150,
        )
        self.rate_scale.pack(side="left", padx=(6, 2))
        ttk.Label(
            tune, textvariable=self.rate_label_var, style="Muted.TLabel", width=5,
        ).pack(side="left")
        ttk.Label(tune, text="TONO", font=self._heading_font(9)).pack(side="left", padx=(18, 0))
        self.pitch_scale = ttk.Scale(
            tune, from_=-12, to=12, variable=self.pitch_var,
            command=self._on_tune_changed, length=120,
        )
        self.pitch_scale.pack(side="left", padx=(6, 2))
        ttk.Label(
            tune, textvariable=self.pitch_label_var, style="Muted.TLabel", width=6,
        ).pack(side="left")
        ttk.Label(
            tune, text="(se guardan en el guion de este vídeo)", style="Muted.TLabel",
        ).pack(side="left", padx=(14, 0))

    def _build_images_section(self, body: tk.Frame) -> None:
        frame = self._card(
            body, "03 · IMÁGENES Y GIFS", 2,
            clear_command=self._clear_images, stretch_col=False,
        )
        frame.grid_columnconfigure(0, weight=1)

        left = tk.Frame(frame, bg=COLORS["card"])
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)

        self.images_tree = ttk.Treeview(
            left, show="tree", selectmode="browse", height=2, style="Images.Treeview"
        )
        self.images_tree.column("#0", width=560, stretch=True)
        self.images_tree.grid(row=0, column=0, sticky="nsew")
        images_scroll = ttk.Scrollbar(left, orient="vertical", command=self.images_tree.yview)
        images_scroll.grid(row=0, column=1, sticky="ns")
        self.images_tree.configure(yscrollcommand=images_scroll.set)
        # Arrastrar una fila para reordenar las imágenes.
        self.images_tree.bind("<ButtonPress-1>", self._on_image_drag_start)
        self.images_tree.bind("<B1-Motion>", self._on_image_drag_motion)
        self.images_tree.bind("<ButtonRelease-1>", self._on_image_drag_end)

        right = tk.Frame(frame, bg=COLORS["card"])
        right.grid(row=0, column=1, sticky="ns", padx=(12, 0))
        ttk.Button(
            right, text="Añadir imágenes o GIF…", style="Secondary.TButton",
            command=self._add_images,
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Button(
            right, text="Quitar", style="Small.TButton", command=self._remove_image
        ).grid(row=1, column=0, sticky="ew", padx=(0, 3), pady=(0, 5))
        ttk.Button(
            right, text="Subir", style="Small.TButton", command=lambda: self._move_image(-1)
        ).grid(row=2, column=0, sticky="ew", padx=(0, 3))
        ttk.Button(
            right, text="Bajar", style="Small.TButton", command=lambda: self._move_image(1)
        ).grid(row=2, column=1, sticky="ew", padx=(3, 0))
        ttk.Label(
            right, textvariable=self.images_info_var, style="Muted.TLabel",
            wraplength=230, justify="left",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def _build_options_section(self, body: tk.Frame) -> None:
        frame = self._card(
            body, "04 · OPCIONES", 3,
            clear_command=self._reset_options,
        )

        # --- fila música ---
        ttk.Checkbutton(
            frame, text="Música de fondo", variable=self.music_enabled_var,
            command=self._toggle_music_controls,
        ).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 5))
        self.music_entry = ttk.Entry(
            frame, textvariable=self.music_path_var, state="readonly", width=34
        )
        self.music_entry.grid(row=0, column=1, sticky="ew", pady=(0, 5))
        self.music_choose_btn = ttk.Button(
            frame, text="Elegir…", style="Small.TButton", command=self._choose_music
        )
        self.music_choose_btn.grid(row=0, column=2, padx=(6, 4), pady=(0, 5))
        self.music_clear_btn = ttk.Button(
            frame, text="Quitar", style="Small.TButton", command=self._clear_music
        )
        self.music_clear_btn.grid(row=0, column=3, padx=(0, 12), pady=(0, 5))
        ttk.Label(frame, text="Volumen").grid(row=0, column=4, sticky="e", padx=(0, 4), pady=(0, 5))
        self.music_scale = ttk.Scale(
            frame, from_=-30, to=0, variable=self.music_volume_var,
            command=self._on_volume_changed, length=110,
        )
        self.music_scale.grid(row=0, column=5, sticky="w", pady=(0, 5))
        ttk.Label(
            frame, textvariable=self.volume_label_var, style="Muted.TLabel", width=8
        ).grid(row=0, column=6, sticky="w", padx=(4, 0), pady=(0, 5))

        # --- fila opciones generales ---
        options_row = tk.Frame(frame, bg=COLORS["card"])
        options_row.grid(row=1, column=0, columnspan=7, sticky="ew", pady=(3, 0))
        ttk.Checkbutton(
            options_row, text="Aceleración AMD (AMF) con fallback automático",
            variable=self.amf_var,
        ).pack(side="left")
        ttk.Checkbutton(
            options_row, text="Abrir vista previa al terminar", variable=self.open_preview_var
        ).pack(side="left", padx=(12, 16))
        ttk.Label(options_row, text="Pausa entre frases (s)").pack(side="left")
        self.pause_phrase_entry = ttk.Entry(
            options_row, textvariable=self.pause_phrase_var, width=6, justify="center"
        )
        self.pause_phrase_entry.pack(side="left", padx=(4, 12))
        ttk.Label(options_row, text="Pausa entre escenas (s)").pack(side="left")
        self.pause_scene_entry = ttk.Entry(
            options_row, textvariable=self.pause_scene_var, width=6, justify="center"
        )
        self.pause_scene_entry.pack(side="left", padx=(4, 0))


    def _build_youtube_section(self, body: tk.Frame) -> None:
        frame = self._card(
            body, "05 · YOUTUBE (OPCIONAL)", 4,
            clear_command=self._reset_youtube,
        )
        frame.grid_columnconfigure(0, weight=1)

        yt_row = tk.Frame(frame, bg=COLORS["card"])
        yt_row.grid(row=0, column=0, sticky="ew", pady=(3, 0))
        yt_row.grid_columnconfigure(0, weight=1)
        ttk.Label(yt_row, text="YOUTUBE", font=self._heading_font(9)).pack(side="left")
        ttk.Label(
            yt_row, textvariable=self.youtube_status_var, style="Muted.TLabel", width=27
        ).pack(side="left", padx=(8, 8))
        self.yt_connect_btn = ttk.Button(
            yt_row, text="Conectar cuenta…", style="Small.TButton", command=self._connect_youtube
        )
        self.yt_connect_btn.pack(side="left")
        self.yt_disconnect_btn = ttk.Button(
            yt_row, text="Desconectar", style="Small.TButton", command=self._disconnect_youtube
        )
        self.yt_disconnect_btn.pack(side="left", padx=(4, 12))
        ttk.Label(yt_row, text="Privacidad:").pack(side="left")
        self.privacy_combo = ttk.Combobox(
            yt_row, textvariable=self.youtube_privacy_var, values=list(PRIVACY_MAP),
            state="readonly", width=11,
        )
        self.privacy_combo.pack(side="left", padx=(4, 12))
        ttk.Checkbutton(
            yt_row, text="Subir a YouTube al terminar", variable=self.youtube_upload_var
        ).pack(side="left")

    def _build_actions_section(self, body: tk.Frame) -> None:
        actions = tk.Frame(body, bg=COLORS["bg"])
        actions.grid(row=5, column=0, sticky="ew", pady=(1, 6))
        actions.grid_columnconfigure(5, weight=1)

        if self.theme_name == "aero":
            self.generate_btn = GlassButton(
                actions, "GENERAR VÍDEO", self._on_generate, variant="primary",
                font=(UI_FAMILY, 11, "bold"), padx=24, pady=10,
            )
            self.preview_btn = GlassButton(
                actions, "Vista previa", self._open_preview, variant="secondary",
                font=(UI_FAMILY, 10, "bold"), padx=16, pady=9,
            )
            self.open_btn = GlassButton(
                actions, "Carpeta de vídeos", self._open_output_folder, variant="secondary",
                font=(UI_FAMILY, 10, "bold"), padx=16, pady=9,
            )
        else:
            self.generate_btn = ttk.Button(
                actions, text="GENERAR VÍDEO", style="Accent.TButton", command=self._on_generate
            )
            self.preview_btn = ttk.Button(
                actions, text="Vista previa", style="Secondary.TButton",
                command=self._open_preview,
            )
            self.open_btn = ttk.Button(
                actions, text="Carpeta de vídeos", style="Secondary.TButton",
                command=self._open_output_folder,
            )
        self.generate_btn.grid(row=0, column=0, sticky="w")
        self.preview_btn.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.open_btn.grid(row=0, column=2, sticky="w", padx=(8, 0))
        if self.theme_name == "aero":
            self.queue_btn = GlassButton(
                actions, "Añadir a cola", self._on_queue_add, variant="secondary",
                font=(UI_FAMILY, 10, "bold"), padx=14, pady=9,
            )
        else:
            self.queue_btn = ttk.Button(
                actions, text="Añadir a cola", style="Secondary.TButton",
                command=self._on_queue_add,
            )
        self.queue_btn.grid(row=0, column=3, sticky="w", padx=(8, 0))
        if self.theme_name == "aero":
            self._cancel_btn = GlassButton(
                actions, "Cancelar", self._on_cancel, variant="secondary",
                font=(UI_FAMILY, 10, "bold"), padx=16, pady=9,
            )
        else:
            self._cancel_btn = ttk.Button(
                actions, text="Cancelar", style="Secondary.TButton", command=self._on_cancel,
            )
        self._cancel_btn.grid(row=0, column=4, sticky="w", padx=(8, 0))
        self._cancel_btn.state(["disabled"])
        self.progress = ttk.Progressbar(
            actions, mode="determinate", value=0, style="Horizontal.TProgressbar"
        )
        self.progress.grid(row=0, column=5, sticky="ew", padx=(18, 0))
        tk.Label(
            actions, textvariable=self.status_var, bg=COLORS["bg"], fg=COLORS["ink"],
            font=(UI_FAMILY, 9, "bold"), anchor="w",
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(6, 0))

    def _build_log_section(self, body: tk.Frame) -> None:
        frame = self._card(
            body, "06 · REGISTRO", 6,
            clear_command=self._clear_log,
            stretch_col=False, expand=True,
        )
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_columnconfigure(1, weight=0)

        self.log_text = tk.Text(
            frame, height=3, wrap="word", relief="flat", bg=COLORS["log_bg"],
            fg=COLORS["log_fg"], insertbackground=COLORS["log_fg"],
            selectbackground=COLORS["select_text"], font=(MONO_FAMILY, 9),
            padx=10, pady=7, state="disabled", highlightthickness=0,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)

    # ----------------------------------------------------------- narration/info
    def _narration_text(self) -> str:
        return self.narration_text.get("1.0", "end-1c").strip()

    def _on_narration_modified(self, _event=None) -> None:
        self.narration_text.edit_modified(False)
        self._update_info()
        if self._draft_ready and not self._restoring:
            self._schedule_draft_save()

    def _estimate_duration_seconds(self, text: str, n_scenes: int) -> float:
        words = len(text.split())
        if not words:
            return 0.0
        sentences = [p for p in re.split(r"(?<=[.?!…])\s+", text) if p.strip()]
        gaps_phrase = max(0, len(sentences) - n_scenes) * DEFAULT_PAUSE_PHRASES
        gaps_scene = max(0, n_scenes - 1) * DEFAULT_PAUSE_SCENES
        return words / 2.2 + gaps_phrase + gaps_scene

    def _update_info(self) -> None:
        text = self._narration_text()
        scenes = split_text_into_scenes(text)
        words = len(text.split())
        if not text:
            self.info_var.set("0 escenas · 0 palabras · —")
        else:
            seconds = self._estimate_duration_seconds(text, len(scenes))
            minutes, secs = divmod(int(round(seconds)), 60)
            self.info_var.set(
                f"{len(scenes)} escena(s) · {words} palabras · ~{minutes}:{secs:02d}"
            )
        if self.image_paths:
            self.images_info_var.set(
                f"{len(self.image_paths)} imagen(es) · {len(scenes) or '—'} escena(s) · "
                "arrastra las filas para reordenar; si faltan imágenes, se repiten en bucle."
            )
        else:
            self.images_info_var.set(
                f"{len(scenes) or '—'} escena(s) detectada(s) · añade al menos una imagen o GIF."
            )

    # ----------------------------------------------------------------- images
    def _make_thumbnail(self, path: Path) -> ImageTk.PhotoImage:
        width, height = 96, 54
        try:
            with Image.open(path) as opened:
                try:
                    opened.seek(0)
                except Exception:  # noqa: BLE001 - GIF/imagen sin frames múltiples
                    pass
                image = ImageOps.exif_transpose(opened).convert("RGB")
                image.thumbnail((width - 6, height - 6), Image.Resampling.LANCZOS)
                canvas = Image.new("RGB", (width, height), _hex_rgb(COLORS["trough"]))
                canvas.paste(image, ((width - image.width) // 2, (height - image.height) // 2))
                return ImageTk.PhotoImage(canvas)
        except Exception:  # noqa: BLE001 - miniatura gris si el archivo no se puede abrir
            return ImageTk.PhotoImage(Image.new("RGB", (width, height), _hex_rgb(COLORS["trough"])))

    def _on_image_drag_start(self, event) -> None:
        item = self.images_tree.identify_row(event.y)
        self._drag_index = int(item) if str(item).isdigit() else None

    def _on_image_drag_motion(self, event) -> None:
        if self._drag_index is None:
            return
        target = self.images_tree.identify_row(event.y)
        if not str(target).isdigit():
            return
        new_index = int(target)
        if new_index == self._drag_index:
            return
        item = self.image_paths.pop(self._drag_index)
        self.image_paths.insert(new_index, item)
        self._drag_index = new_index
        self._rebuild_images(select_index=new_index)

    def _on_image_drag_end(self, _event=None) -> None:
        if self._drag_index is None:
            return
        self._drag_index = None
        if self._draft_ready and not self._restoring:
            self._schedule_draft_save()

    def _rebuild_images(self, select_index: int | None = None) -> None:
        self.images_tree.delete(*self.images_tree.get_children())
        self._thumbs = []
        for idx, path in enumerate(self.image_paths):
            thumb = self._make_thumbnail(path)
            self._thumbs.append(thumb)
            self.images_tree.insert("", "end", iid=str(idx), text=f"{idx + 1}.  {path.name}", image=thumb)
        if select_index is not None and self.image_paths:
            select_index = max(0, min(select_index, len(self.image_paths) - 1))
            iid = str(select_index)
            self.images_tree.selection_set(iid)
            self.images_tree.focus(iid)
            self.images_tree.see(iid)
        self._update_info()
        if self._draft_ready and not self._restoring:
            self._schedule_draft_save()

    def _selected_image_index(self) -> int | None:
        selection = self.images_tree.selection()
        if not selection:
            return None
        try:
            return int(selection[0])
        except ValueError:
            return None

    def _add_images(self) -> None:
        raw_paths = filedialog.askopenfilenames(
            parent=self.root,
            title="Elegir imágenes o GIF",
            filetypes=[("Imágenes y GIF", IMAGE_PATTERNS), ("Todos los archivos", "*.*")],
        )
        if not raw_paths:
            return
        added = 0
        for raw in raw_paths:
            path = Path(raw)
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
                self.image_paths.append(path)
                added += 1
        if added:
            self._rebuild_images(select_index=len(self.image_paths) - 1)
        else:
            messagebox.showwarning(
                "Formato no soportado",
                "Los archivos elegidos no son imágenes compatibles (jpg, jpeg, png, gif, webp).",
                parent=self.root,
            )

    def _remove_image(self) -> None:
        idx = self._selected_image_index()
        if idx is None:
            return
        self.image_paths.pop(idx)
        self._rebuild_images(select_index=min(idx, len(self.image_paths) - 1) if self.image_paths else None)

    def _move_image(self, delta: int) -> None:
        idx = self._selected_image_index()
        if idx is None:
            return
        new_idx = idx + delta
        if not (0 <= new_idx < len(self.image_paths)):
            return
        self.image_paths[idx], self.image_paths[new_idx] = self.image_paths[new_idx], self.image_paths[idx]
        self._rebuild_images(select_index=new_idx)

    # ------------------------------------------------------------------ music
    def _choose_music(self) -> None:
        raw = filedialog.askopenfilename(
            parent=self.root,
            title="Elegir música de fondo",
            filetypes=[("Audio", MUSIC_PATTERNS), ("Todos los archivos", "*.*")],
        )
        if not raw:
            return
        if Path(raw).suffix.lower() not in MUSIC_EXTENSIONS:
            messagebox.showwarning(
                "Formato no soportado",
                "Elige un archivo de audio compatible (mp3, wav, m4a, aac, ogg, flac).",
                parent=self.root,
            )
            return
        self.music_path_var.set(raw)
        self.music_enabled_var.set(True)
        self._toggle_music_controls()

    def _clear_music(self) -> None:
        self.music_path_var.set("")
        self.music_enabled_var.set(False)
        self._toggle_music_controls()

    def _toggle_music_controls(self) -> None:
        enabled = bool(self.music_enabled_var.get())
        state = ["!disabled"] if enabled else ["disabled"]
        self.music_choose_btn.state(state)
        self.music_clear_btn.state(state)
        self.music_scale.state(state)

    def _on_volume_changed(self, value: str) -> None:
        try:
            self.volume_label_var.set(f"{float(value):.0f} dB")
        except ValueError:
            pass

    # ------------------------------------------------------------------- log
    def _append_log(self, line: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    # --------------------------------------------------------------- validation
    def _warn(self, title: str, message: str, focus: tk.Widget | None = None) -> None:
        messagebox.showwarning(title, message, parent=self.root)
        if focus is not None:
            focus.focus_set()

    def _collect_request(self) -> dict | None:
        title = self.title_var.get().strip()
        if not title:
            self._warn("Falta el título", "Escribe un título para el vídeo.", self.title_entry)
            return None
        text = self._narration_text()
        if not text:
            self._warn(
                "Falta la narración",
                "Escribe el texto que se narrará en el recuadro de narración.",
                self.narration_text,
            )
            return None
        if not PRONOUNCEABLE_RE.search(text):
            self._warn(
                "Narración no válida",
                "La narración debe contener texto que se pueda pronunciar.",
                self.narration_text,
            )
            return None
        if not self.image_paths:
            self._warn(
                "Faltan imágenes",
                "Añade al menos una imagen o GIF para el vídeo.",
            )
            return None

        try:
            phrase_gap = float(self.pause_phrase_var.get().strip().replace(",", "."))
            scene_gap = float(self.pause_scene_var.get().strip().replace(",", "."))
        except ValueError:
            self._warn("Pausas no válidas", "Las pausas deben ser números en segundos (ej. 0.30 y 0.55).")
            return None
        if not (0.0 <= phrase_gap <= 5.0) or not (0.0 <= scene_gap <= 5.0):
            self._warn("Pausas fuera de rango", "Las pausas deben estar entre 0 y 5 segundos.")
            return None

        music_enabled = bool(self.music_enabled_var.get())
        music_file = None
        if music_enabled:
            raw_music = self.music_path_var.get().strip()
            if not raw_music:
                self._warn("Falta la música", "Elige un archivo de música o desmarca «Música de fondo».")
                return None
            music_path = Path(raw_music)
            if not music_path.is_file():
                self._warn("Música no encontrada", f"No existe el archivo:\n{raw_music}")
                return None
            if music_path.suffix.lower() not in MUSIC_EXTENSIONS:
                self._warn("Música no válida", "Elige un archivo de audio compatible (mp3, wav, m4a, aac, ogg, flac).")
                return None
            music_file = raw_music

        profile = self.profile_var.get().strip()
        if profile not in self.profiles:
            self._warn("Perfil no válido", "Elige un perfil de la lista.")
            return None

        return {
            "title": title,
            "text": text,
            "image_files": list(self.image_paths),
            "music_file": music_file,
            "music_enabled": music_enabled,
            "profile": profile,
            "voice": self._current_voice_id(),
            "rate": self._current_rate(),
            "pitch": self._current_pitch(),
            "aspect": self.aspect_var.get(),
            "subtitles": bool(self.subtitles_var.get()),
            "subtitle_size": SUBTITLE_SIZE_MAP.get(self.subtitle_size_var.get(), "normal"),
            "subtitle_color": SUBTITLE_COLOR_MAP.get(self.subtitle_color_var.get(), "white"),
            "music_volume_db": round(float(self.music_volume_var.get()), 1),
            "pause_between_phrases": phrase_gap,
            "pause_between_scenes": scene_gap,
            "use_amf": bool(self.amf_var.get()),
        }

    # -------------------------------------------------------------- generation
    def _set_running(self, running: bool) -> None:
        self._running = running
        if running:
            self._cancel_event.clear()
            self.generate_btn.state(["disabled"])
            if self._cancel_btn is not None:
                self._cancel_btn.state(["!disabled"])
            self.progress.configure(mode="determinate", value=0)
            self.status_var.set("Generando vídeo… esto puede tardar varios minutos.")
        else:
            self.generate_btn.state(["!disabled"])
            if self._cancel_btn is not None:
                self._cancel_btn.state(["disabled"])
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)

    def _on_cancel(self) -> None:
        if not self._running or self._cancel_event.is_set():
            return
        self._cancel_event.set()
        if self._cancel_btn is not None:
            self._cancel_btn.state(["disabled"])
        if self._job_queue:
            self._append_log(f"Cola vaciada ({len(self._job_queue)} pendiente(s)).")
            self._job_queue.clear()
            self._update_queue_button()
        self.status_var.set("Cancelando… se detendrá al terminar el paso actual.")
        self._append_log("Cancelación solicitada: parando la generación…")

    def _on_generate(self) -> None:
        if self._running:
            messagebox.showinfo("Generación en curso", "Espera a que termine el vídeo actual.", parent=self.root)
            return
        if self.youtube_upload_var.get() and not youtube_uploader.is_connected(self.base):
            self._warn(
                "YouTube sin conectar",
                "Para subir automáticamente al terminar, conecta primero tu cuenta de YouTube "
                "en «5 · YOUTUBE (OPCIONAL) → Conectar cuenta…» (o desmarca «Subir a YouTube al terminar»).\n\n"
                "Pulsa F1 para ver la Ayuda paso a paso.",
            )
            return
        if not self._check_ffmpeg():
            messagebox.showerror(
                "FFmpeg no encontrado",
                "VIDEOFACTORY necesita FFmpeg y ffprobe.\n\n"
                "Instálalos con:\n  winget install Gyan.FFmpeg\n"
                "o coloca ffmpeg.exe y ffprobe.exe junto a la aplicación, y vuelve a abrirla.",
                parent=self.root,
            )
            return
        request = self._collect_request()
        if request is None:
            return

        self._clear_log()
        self._set_running(True)
        self._append_log(
            f"Creando «{request['title']}» · "
            f"{'Short 9:16' if request['aspect'] == '9:16' else 'Vídeo 16:9'} · perfil {request['profile']}"
        )
        self._worker = threading.Thread(target=self._run_worker, args=(request,), daemon=True)
        self._worker.start()

    # ------------------------------------------------------------------ cola
    def _update_queue_button(self) -> None:
        count = len(self._job_queue)
        text = f"Añadir a cola ({count})" if count else "Añadir a cola"
        try:
            self.queue_btn.configure(text=text)
        except (AttributeError, tk.TclError):
            pass

    def _on_queue_add(self) -> None:
        request = self._collect_request()
        if request is None:
            return
        self._job_queue.append(request)
        self._update_queue_button()
        self._append_log(
            f"En cola: «{request['title']}» ({len(self._job_queue)} pendiente(s))."
        )
        if not self._running:
            self._start_next_job()

    def _start_next_job(self) -> None:
        if self._running or not self._job_queue:
            return
        request = self._job_queue.pop(0)
        self._update_queue_button()
        self._clear_log()
        self._set_running(True)
        self._append_log(
            f"Creando «{request['title']}» · "
            f"{'Short 9:16' if request['aspect'] == '9:16' else 'Vídeo 16:9'} · perfil {request['profile']}"
        )
        self._worker = threading.Thread(target=self._run_worker, args=(request,), daemon=True)
        self._worker.start()

    def _on_job_finished(self) -> None:
        if self._job_queue:
            try:
                self.root.after(600, self._start_next_job)
            except tk.TclError:
                pass

    def _run_worker(self, request: dict) -> None:
        writer = _QueueWriter(self._queue)
        pipeline.set_cancel_event(self._cancel_event)
        pipeline.set_progress_callback(
            lambda pct, msg: self._queue.put(("progress", (pct, msg)))
        )
        try:
            with redirect_stdout(writer), redirect_stderr(writer):
                print("Copiando imágenes/música y creando el guion…")
                self._queue.put(("progress", (2, "Creando el guion y copiando archivos…")))
                script_path, data = create_project(
                    title=request["title"],
                    text=request["text"],
                    image_files=request["image_files"],
                    music_file=request["music_file"],
                    profile=request["profile"],
                    aspect=request["aspect"],
                    subtitles=request["subtitles"],
                    music_volume_db=request["music_volume_db"],
                    pause_between_phrases=request["pause_between_phrases"],
                    pause_between_scenes=request["pause_between_scenes"],
                    voice=request.get("voice"),
                    rate=request.get("rate"),
                    pitch=request.get("pitch"),
                    subtitle_size=request.get("subtitle_size"),
                    subtitle_color=request.get("subtitle_color"),
                )
                print(
                    f"Guion guardado: input_scripts/{script_path.name} "
                    f"({len(data['scenes'])} escenas)"
                )
                writer.flush()
                video_path = asyncio.run(
                    pipeline.build_video(
                        script_path,
                        no_amf=not request["use_amf"],
                        no_music=not request["music_enabled"],
                    )
                )
                writer.flush()
            self._queue.put(("done", str(video_path)))
        except pipeline.RenderCancelled:
            writer.flush()
            self._queue.put(("cancelled", None))
        except Exception as exc:  # noqa: BLE001 - se informa en la interfaz
            writer.flush()
            detail = "; ".join(exc.errors) if isinstance(exc, ValidationError) else str(exc)
            self._queue.put(("error", detail or type(exc).__name__))
        finally:
            pipeline.set_cancel_event(None)
            pipeline.set_progress_callback(None)

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "done":
                    self._finish_ok(Path(payload))
                elif kind == "error":
                    self._finish_error(payload)
                elif kind == "cancelled":
                    self._finish_cancelled()
                elif kind == "progress":
                    pct, msg = payload
                    try:
                        self.progress.configure(mode="determinate", value=float(pct))
                    except (tk.TclError, ValueError):
                        pass
                    self.status_var.set(str(msg))
                elif kind == "yt_status":
                    self._append_log(f"YouTube: {payload}")
                    self.status_var.set(str(payload))
                elif kind == "yt_connected":
                    self._on_youtube_connected()
                elif kind == "yt_error":
                    self._on_youtube_error(str(payload))
                elif kind == "upload_progress":
                    self._on_upload_progress(payload)
                elif kind == "upload_done":
                    self._on_upload_done(payload)
                elif kind == "upload_error":
                    self._on_upload_error(payload)
                elif kind == "voice_ok":
                    self._on_voice_ok(str(payload))
                elif kind == "voice_error":
                    self._on_voice_error(str(payload))
        except queue.Empty:
            pass
        try:
            self.root.after(80, self._poll_queue)
        except tk.TclError:
            pass

    def _finish_ok(self, video_path: Path) -> None:
        self._last_video = video_path
        self._set_running(False)
        self.status_var.set(f"Vídeo listo: {video_path.name}")
        self._append_log(f"OK: vídeo generado en {video_path}")
        self._append_log(f"OK: metadata YouTube en {video_path.parent / 'youtube.txt'}")
        if self.open_preview_var.get():
            self._open_preview(select=video_path)
        if self.youtube_upload_var.get():
            self._start_upload(video_path)
        self._on_job_finished()

    def _finish_error(self, message: str) -> None:
        self._set_running(False)
        self.status_var.set("Error al generar · revisa el registro")
        self._append_log(f"[error] {message}")
        messagebox.showerror(
            "No se pudo generar el vídeo",
            message[:2000] + ("…" if len(message) > 2000 else ""),
            parent=self.root,
        )
        self._on_job_finished()

    def _finish_cancelled(self) -> None:
        self._set_running(False)
        self.status_var.set("Generación cancelada.")
        self._append_log("[aviso] Generación cancelada por el usuario.")
        self._on_job_finished()

    # ------------------------------------------------------------------ folder
    def _open_folder(self, folder: Path) -> None:
        try:
            folder = Path(folder)
            folder.mkdir(parents=True, exist_ok=True)
            if sys.platform.startswith("win"):
                os.startfile(str(folder))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except Exception as exc:  # noqa: BLE001
            self._append_log(f"[aviso] No se pudo abrir la carpeta: {exc}")

    def _reveal_in_folder(self, target: Path) -> None:
        """Abre el Explorador con el archivo seleccionado (o la carpeta si es una carpeta)."""
        target = Path(target)
        try:
            if sys.platform.startswith("win"):
                if target.is_file():
                    subprocess.Popen(["explorer", f"/select,{target}"])
                else:
                    os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(target)] if target.is_file() else ["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target if target.is_dir() else target.parent)])
        except Exception as exc:  # noqa: BLE001
            self._append_log(f"[aviso] No se pudo abrir la carpeta: {exc}")
            self._open_folder(target if target.is_dir() else target.parent)

    def _open_output_folder(self, target: Path | None = None) -> None:
        if target is not None and Path(target).exists():
            self._reveal_in_folder(Path(target))
            return
        folder = self.base / "output"
        folder.mkdir(parents=True, exist_ok=True)
        last = self._last_video
        if last is not None and last.is_file() and last.parent.parent == folder:
            self._reveal_in_folder(last)
        else:
            self._open_folder(folder)

    # ----------------------------------------------------------------- YouTube
    def _update_youtube_status(self) -> None:
        try:
            configured = youtube_uploader.load_client_config(self.base) is not None
            connected = youtube_uploader.is_connected(self.base)
        except Exception:  # noqa: BLE001
            configured = connected = False
        self._yt_connected = connected
        if self._connecting_yt:
            self.youtube_status_var.set("esperando autorización en el navegador…")
            self.yt_connect_btn.state(["disabled"])
            self.yt_disconnect_btn.state(["disabled"])
        else:
            if connected:
                self.youtube_status_var.set("conectada")
            elif configured:
                self.youtube_status_var.set("sin conectar")
            else:
                self.youtube_status_var.set("falta configurar credenciales")
            self.yt_connect_btn.state(["!disabled"])
            self.yt_disconnect_btn.state(["!disabled"] if (connected or configured) else ["disabled"])
        self._refresh_preview_buttons()

    def _connect_youtube(self) -> None:
        if self._connecting_yt:
            return
        if youtube_uploader.load_client_config(self.base) is None:
            messagebox.showinfo(
                "Conectar con YouTube",
                "Primero elige el archivo JSON de credenciales de Google "
                "(ID de cliente OAuth de tipo «Aplicación de escritorio»).\n\n"
                "En el siguiente cuadro de diálogo selecciónalo. Si todavía no lo tienes, "
                "pulsa Cancelar para ver la Ayuda paso a paso.",
                parent=self.root,
            )
            raw = filedialog.askopenfilename(
                parent=self.root,
                title="Elegir JSON de credenciales OAuth de Google (Cancelar = ver Ayuda)",
                filetypes=[("Credenciales JSON de Google", "*.json"), ("Todos los archivos", "*.*")],
            )
            if not raw:
                self._open_help("Subir a YouTube")
                return
            try:
                dest = youtube_uploader.import_client_config(raw, self.base)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror(
                    "Credenciales no válidas",
                    f"{exc}\n\nSe abrirá la Ayuda de YouTube para ver cómo obtenerlas.",
                    parent=self.root,
                )
                self._open_help("Subir a YouTube")
                return
            self._append_log(f"YouTube: credenciales guardadas en {dest.name}")
            self._update_youtube_status()
        self._connecting_yt = True
        self._update_youtube_status()
        self._append_log("YouTube: abriendo el navegador para autorizar la cuenta…")
        threading.Thread(target=self._run_youtube_connect, daemon=True).start()

    def _run_youtube_connect(self) -> None:
        try:
            youtube_uploader.run_oauth_flow(
                self.base, status_cb=lambda text: self._queue.put(("yt_status", text))
            )
        except youtube_uploader.YouTubeError as exc:
            self._queue.put(("yt_error", str(exc)))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("yt_error", f"{type(exc).__name__}: {exc}"))
        else:
            self._queue.put(("yt_connected", None))

    def _on_youtube_connected(self) -> None:
        self._connecting_yt = False
        self._update_youtube_status()
        self._append_log("YouTube: cuenta conectada correctamente.")
        self.status_var.set("YouTube conectado. Ya puedes subir vídeos.")
        messagebox.showinfo(
            "YouTube conectado",
            "Tu cuenta de YouTube ya está conectada.\n\n"
            "Para subir automáticamente al generar, marca «Subir a YouTube al terminar» "
            "en 5 · YOUTUBE (OPCIONAL).\n"
            "También puedes subir cualquier vídeo desde «Mis vídeos» → «Subir a YouTube».",
            parent=self.root,
        )

    def _on_youtube_error(self, message: str) -> None:
        self._connecting_yt = False
        self._update_youtube_status()
        self._append_log(f"[error YouTube] {message}")
        self.status_var.set("No se pudo conectar con YouTube · revisa el registro")
        messagebox.showerror(
            "No se pudo conectar con YouTube",
            f"{message}\n\nPulsa F1 para ver la sección «Subir a YouTube» de la Ayuda.",
            parent=self.root,
        )

    def _disconnect_youtube(self) -> None:
        if self._uploading:
            messagebox.showinfo("Subida en curso", "Espera a que termine la subida antes de desconectar.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Desconectar YouTube",
            "Se borrará el acceso guardado en este equipo (el canal y sus vídeos no se tocan).\n"
            "¿Desconectar la cuenta de YouTube?",
            parent=self.root,
        ):
            return
        youtube_uploader.clear_token(self.base)
        self._connecting_yt = False
        self._append_log("YouTube: cuenta desconectada (token local eliminado).")
        self._update_youtube_status()

    def _start_upload(self, video_path: Path) -> bool:
        video_path = Path(video_path)
        if self._uploading:
            messagebox.showinfo(
                "Subida en curso",
                "Ya se está subiendo un vídeo a YouTube. Espera a que termine.",
                parent=self._dialog_parent(),
            )
            return False
        if not video_path.is_file():
            messagebox.showerror("Vídeo no encontrado", f"No existe el archivo:\n{video_path}", parent=self._dialog_parent())
            return False
        if not youtube_uploader.is_connected(self.base):
            messagebox.showwarning(
                "YouTube sin conectar",
                "Conecta primero tu cuenta de YouTube en «5 · YOUTUBE (OPCIONAL) → Conectar cuenta…».\n"
                "Si aún no tienes credenciales de Google, pulsa F1 y mira la sección «Subir a YouTube».",
                parent=self._dialog_parent(),
            )
            return False
        privacy = PRIVACY_MAP.get(self.youtube_privacy_var.get(), "private")
        self._uploading = True
        self._append_log(f"YouTube: preparando subida de {video_path.name} (privacidad: {privacy})…")
        self.status_var.set("Subiendo vídeo a YouTube…")
        self._refresh_preview_buttons()
        threading.Thread(target=self._run_upload, args=(video_path, privacy), daemon=True).start()
        return True

    def _run_upload(self, video_path: Path, privacy: str) -> None:
        last = [-1]

        def progress(uploaded: int, total: int) -> None:
            pct = int(uploaded * 100 / total) if total else 100
            if pct >= last[0] + 5 or pct == 100:
                last[0] = pct
                self._queue.put(("upload_progress", (str(video_path), pct)))

        try:
            meta: dict = {}
            meta_path = video_path.parent / "youtube.json"
            if meta_path.is_file():
                try:
                    loaded = json.loads(meta_path.read_text(encoding="utf-8-sig"))
                    if isinstance(loaded, dict):
                        meta = loaded
                except Exception:  # noqa: BLE001
                    meta = {}
            result = youtube_uploader.upload_video(
                video_path, meta, privacy=privacy, base=self.base, progress_cb=progress
            )
            youtube_uploader.record_upload(video_path.parent, result)
        except youtube_uploader.YouTubeError as exc:
            self._queue.put(("upload_error", (str(video_path), str(exc))))
        except Exception as exc:  # noqa: BLE001
            self._queue.put(("upload_error", (str(video_path), f"{type(exc).__name__}: {exc}")))
        else:
            self._queue.put(("upload_done", (str(video_path), result)))

    def _on_upload_progress(self, payload: tuple[str, int]) -> None:
        _raw, pct = payload
        self._append_log(f"YouTube: subiendo… {pct}%")
        self.status_var.set(f"Subiendo a YouTube… {pct}%")

    def _on_upload_done(self, payload: tuple[str, dict]) -> None:
        raw, result = payload
        self._uploading = False
        url = str(result.get("url") or "")
        privacy = str(result.get("privacy_status") or "")
        self._append_log(f"OK: vídeo subido a YouTube ({privacy}): {url}")
        self.status_var.set(f"Vídeo subido a YouTube: {url}")
        self._refresh_preview(select=Path(raw))
        messagebox.showinfo(
            "Vídeo subido a YouTube",
            f"El vídeo se subió correctamente.\n\nEnlace: {url}\nPrivacidad: {privacy}\n\n"
            f"El enlace también quedó guardado en {Path(raw).parent / 'youtube.txt'}.",
            parent=self._dialog_parent(),
        )

    def _on_upload_error(self, payload: tuple[str, str]) -> None:
        raw, message = payload
        self._uploading = False
        self._append_log(f"[error YouTube] {message}")
        self.status_var.set("Error al subir a YouTube · revisa el registro")
        self._refresh_preview_buttons()
        messagebox.showerror(
            "No se pudo subir a YouTube",
            f"{message}\n\nSi el problema continúa, pulsa F1 y revisa «Subir a YouTube» en la Ayuda.",
            parent=self._dialog_parent(),
        )
        _ = raw

    def _dialog_parent(self) -> tk.Misc:
        win = self._preview_win
        try:
            if win is not None and win.winfo_exists():
                return win
        except tk.TclError:
            pass
        return self.root

    # -------------------------------------------------------------- vista previa
    def _list_output_videos(self) -> list[Path]:
        out_root = self.base / "output"
        if not out_root.is_dir():
            return []
        videos = [p for p in out_root.glob("*/*.mp4") if p.is_file()]
        videos.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return videos

    @staticmethod
    def _load_meta(out_dir: Path) -> dict:
        path = out_dir / "youtube.json"
        if not path.is_file():
            return {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _open_preview(self, select: Path | None = None, _event=None) -> None:
        win = self._preview_win
        if win is not None:
            try:
                if win.winfo_exists():
                    win.deiconify()
                    win.lift()
                    win.focus_set()
                    self._refresh_preview(select=select)
                    return
            except tk.TclError:
                pass
        self._preview_win = None
        win = tk.Toplevel(self.root)
        self._preview_win = win
        win.title(f"Mis vídeos · {APP_TITLE}")
        win.configure(bg=COLORS["bg"])
        win.geometry("1180x660")
        win.minsize(940, 560)
        self._apply_icon_to(win)
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(0, weight=1)

        left = ttk.Frame(win, style="App.TFrame", padding=(12, 12, 6, 12))
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_rowconfigure(1, weight=1)
        ttk.Label(left, text="Vídeos generados", style="Status.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )
        list_wrap = ttk.Frame(left, style="App.TFrame")
        list_wrap.grid(row=1, column=0, sticky="nsew")
        list_wrap.grid_rowconfigure(0, weight=1)
        list_wrap.grid_columnconfigure(0, weight=1)
        self._preview_list = tk.Listbox(
            list_wrap, width=34, activestyle="none", exportselection=False,
            font=(UI_FAMILY, 10), relief="flat", highlightthickness=2,
            highlightbackground=COLORS["border"], highlightcolor=COLORS["border"],
            selectbackground=COLORS["select_bg"], selectforeground=COLORS["select_fg"],
            bg=COLORS["input_bg"], fg=COLORS["input_fg"],
        )
        self._preview_list.grid(row=0, column=0, sticky="nsew")
        lb_scroll = ttk.Scrollbar(list_wrap, orient="vertical", command=self._preview_list.yview)
        lb_scroll.grid(row=0, column=1, sticky="ns")
        self._preview_list.configure(yscrollcommand=lb_scroll.set)
        self._preview_list.bind("<<ListboxSelect>>", lambda _e: self._on_preview_select())
        self._preview_list.bind("<Double-Button-1>", lambda _e: self._preview_play())
        ttk.Button(
            left, text="Actualizar lista", style="Small.TButton",
            command=lambda: self._refresh_preview(),
        ).grid(row=2, column=0, sticky="w", pady=(8, 0))

        right = ttk.Frame(win, style="App.TFrame", padding=(6, 12, 12, 12))
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

        top = ttk.Frame(right, style="Card.TFrame", padding=12)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(1, weight=1)
        self._preview_thumb_label = ttk.Label(top, style="Card.TLabel")
        self._preview_thumb_label.grid(row=0, column=0, rowspan=3, sticky="nw", padx=(0, 14))
        self._preview_title_var = tk.StringVar(value="")
        self._preview_meta_var = tk.StringVar(value="")
        self._preview_yt_var = tk.StringVar(value="")
        ttk.Label(
            top, textvariable=self._preview_title_var, style="Card.TLabel",
            font=("Segoe UI Semibold", 13), wraplength=520, justify="left",
        ).grid(row=0, column=1, sticky="w")
        ttk.Label(
            top, textvariable=self._preview_meta_var, style="Muted.TLabel", justify="left",
        ).grid(row=1, column=1, sticky="nw", pady=(6, 0))
        tk.Label(
            top, textvariable=self._preview_yt_var, bg=COLORS["card"], fg=COLORS["accent"],
            font=("Segoe UI Semibold", 9), justify="left", wraplength=520, anchor="w",
        ).grid(row=2, column=1, sticky="w", pady=(4, 0))

        ttk.Label(
            right, text="Metadata para YouTube (youtube.txt)", style="Status.TLabel"
        ).grid(row=1, column=0, sticky="w", pady=(10, 4))
        meta_wrap = ttk.Frame(right, style="Card.TFrame")
        meta_wrap.grid(row=2, column=0, sticky="nsew")
        meta_wrap.grid_rowconfigure(0, weight=1)
        meta_wrap.grid_columnconfigure(0, weight=1)
        self._preview_meta_text = tk.Text(
            meta_wrap, wrap="word", relief="flat", font=(MONO_FAMILY, 9),
            bg=COLORS["input_bg"], fg=COLORS["input_fg"], padx=12, pady=10, state="disabled",
            highlightthickness=2, highlightbackground=COLORS["border"],
            selectbackground=COLORS["select_text"], insertbackground=COLORS["input_fg"],
        )
        self._preview_meta_text.grid(row=0, column=0, sticky="nsew")
        meta_scroll = ttk.Scrollbar(meta_wrap, orient="vertical", command=self._preview_meta_text.yview)
        meta_scroll.grid(row=0, column=1, sticky="ns")
        self._preview_meta_text.configure(yscrollcommand=meta_scroll.set)

        btns = ttk.Frame(right, style="App.TFrame")
        btns.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        self._preview_play_btn = ttk.Button(
            btns, text="▶ Reproducir", style="Accent.TButton", command=self._preview_play
        )
        self._preview_play_btn.pack(side="left")
        self._preview_folder_btn = ttk.Button(
            btns, text="Abrir carpeta", style="Secondary.TButton", command=self._preview_open_folder
        )
        self._preview_folder_btn.pack(side="left", padx=(8, 0))
        self._preview_copy_btn = ttk.Button(
            btns, text="Copiar metadata", style="Secondary.TButton", command=self._preview_copy_metadata
        )
        self._preview_copy_btn.pack(side="left", padx=(8, 0))
        self._preview_upload_btn = ttk.Button(
            btns, text="Subir a YouTube", style="Secondary.TButton",
            command=self._preview_upload, state="disabled",
        )
        self._preview_upload_btn.pack(side="left", padx=(8, 0))
        self._preview_open_yt_btn = ttk.Button(
            btns, text="Abrir en YouTube", style="Secondary.TButton",
            command=self._preview_open_youtube, state="disabled",
        )
        self._preview_open_yt_btn.pack(side="left", padx=(8, 0))
        ttk.Button(
            btns, text="Cerrar", style="Secondary.TButton", command=self._close_preview
        ).pack(side="right")

        win.protocol("WM_DELETE_WINDOW", self._close_preview)
        self._refresh_preview(select=select)

    def _close_preview(self) -> None:
        win = self._preview_win
        self._preview_win = None
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass

    def _preview_selected_path(self) -> Path | None:
        lb = self._preview_list
        if lb is None:
            return None
        try:
            selection = lb.curselection()
        except tk.TclError:
            return None
        if not selection:
            return None
        idx = int(selection[0])
        if 0 <= idx < len(self._preview_videos):
            return self._preview_videos[idx]
        return None

    def _refresh_preview(self, select: Path | None = None) -> None:
        win = self._preview_win
        if win is None or self._preview_list is None:
            return
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        videos = self._list_output_videos()
        previous = select if select is not None else self._preview_current
        self._preview_videos = videos
        lb = self._preview_list
        lb.delete(0, "end")
        target_idx = 0
        if videos:
            for i, video in enumerate(videos):
                when = datetime.fromtimestamp(video.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
                lb.insert("end", f"{video.parent.name}  ·  {when}")
                if previous is not None:
                    try:
                        if video.resolve() == Path(previous).resolve():
                            target_idx = i
                    except OSError:
                        pass
            lb.selection_set(target_idx)
            lb.activate(target_idx)
            lb.see(target_idx)
        self._on_preview_select()

    def _on_preview_select(self) -> None:
        win = self._preview_win
        if win is None or self._preview_meta_text is None:
            return
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        video = self._preview_selected_path()
        if video is None:
            self._preview_current = None
            self._preview_yt_url = None
            self._preview_title_var.set("Todavía no hay vídeos")
            self._preview_meta_var.set(
                "Genera tu primer vídeo y aparecerá aquí con su vista previa, su metadata y botones para reproducirlo o subirlo."
            )
            self._preview_yt_var.set("")
            self._set_preview_text("")
            self._show_thumbnail(None)
            self._refresh_preview_buttons()
            return
        self._preview_current = video
        out_dir = video.parent
        meta = self._load_meta(out_dir)
        title = str(meta.get("title") or video.stem)
        try:
            size_mb = video.stat().st_size / (1024 * 1024)
            when = datetime.fromtimestamp(video.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
        except OSError:
            size_mb = 0.0
            when = "—"
        duration = self._video_duration(video)
        dur_text = self._format_duration(duration) if duration else "—"
        yt_url = str(meta.get("youtube_url") or meta.get("youtube_watch_url") or "").strip()
        lines = [
            f"Archivo: {video.name}",
            f"Tamaño: {size_mb:.1f} MB  ·  Duración: {dur_text}",
            f"Modificado: {when}",
        ]
        if yt_url:
            privacy = meta.get("privacy_status") or ""
            uploaded = str(meta.get("uploaded_at") or "")[:10]
            extra = " · ".join(part for part in (privacy, uploaded) if part)
            lines.append("YouTube: subido" + (f" ({extra})" if extra else ""))
        else:
            lines.append("YouTube: aún no subido")
        self._preview_title_var.set(title)
        self._preview_meta_var.set("\n".join(lines))
        self._preview_yt_url = yt_url or None
        self._preview_yt_var.set(f"Enlace: {yt_url}" if yt_url else "")
        txt_path = out_dir / "youtube.txt"
        text = ""
        if txt_path.is_file():
            try:
                text = txt_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
        self._set_preview_text(text)
        self._show_thumbnail(video)
        self._refresh_preview_buttons()

    def _set_preview_text(self, text: str) -> None:
        widget = self._preview_meta_text
        if widget is None:
            return
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text.strip() or "Sin metadata para este vídeo.")
        widget.configure(state="disabled")
        widget.yview_moveto(0)

    def _refresh_preview_buttons(self) -> None:
        win = self._preview_win
        if win is None:
            return
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        has_video = self._preview_current is not None and self._preview_current.is_file()
        state_video = ["!disabled"] if has_video else ["disabled"]
        self._preview_play_btn.state(state_video)
        self._preview_folder_btn.state(state_video)
        self._preview_copy_btn.state(state_video)
        self._preview_upload_btn.configure(text="Subiendo…" if self._uploading else "Subir a YouTube")
        self._preview_upload_btn.state(
            ["!disabled"] if (has_video and not self._uploading) else ["disabled"]
        )
        self._preview_open_yt_btn.state(
            ["!disabled"] if (has_video and self._preview_yt_url) else ["disabled"]
        )

    def _show_thumbnail(self, video: Path | None) -> None:
        try:
            thumb_bg = _hex_rgb(COLORS["thumb_bg"])
            if video is None:
                image = Image.new("RGB", (300, 170), thumb_bg)
                self._preview_photo = ImageTk.PhotoImage(image)
                self._preview_thumb_label.configure(image=self._preview_photo)
                return
            image = self._video_thumbnail(video)
            if image is None:
                image = Image.new("RGB", (300, 170), thumb_bg)
            self._preview_photo = ImageTk.PhotoImage(image)
            self._preview_thumb_label.configure(image=self._preview_photo)
        except Exception:  # noqa: BLE001
            self._preview_photo = None

    def _video_thumbnail(self, video: Path) -> Image.Image | None:
        try:
            stat = video.stat()
            key = hashlib.sha1(
                f"{video.resolve()}|{stat.st_size}|{int(stat.st_mtime)}".encode("utf-8")
            ).hexdigest()[:14]
            cache_dir = Path(tempfile.gettempdir()) / "videofactory_thumbs"
            cache_dir.mkdir(parents=True, exist_ok=True)
            target = cache_dir / f"{key}.jpg"
            if not target.is_file():
                ffmpeg = shutil.which("ffmpeg")
                if not ffmpeg:
                    return None
                for seek in ("1", "0"):
                    cmd = [
                        ffmpeg, "-y", "-loglevel", "error", "-ss", seek, "-i", str(video),
                        "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", str(target),
                    ]
                    try:
                        subprocess.run(
                            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=30, check=False, creationflags=_NO_WINDOW,
                        )
                    except Exception:  # noqa: BLE001
                        continue
                    if target.is_file() and target.stat().st_size > 0:
                        break
            if not target.is_file() or target.stat().st_size == 0:
                return None
            with Image.open(target) as opened:
                frame = opened.convert("RGB")
            frame.thumbnail((300, 170), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (300, 170), _hex_rgb(COLORS["thumb_bg"]))
            canvas.paste(frame, ((300 - frame.width) // 2, (170 - frame.height) // 2))
            return canvas
        except Exception:  # noqa: BLE001
            return None

    def _video_duration(self, video: Path) -> float:
        key = str(video)
        if key in self._duration_cache:
            return self._duration_cache[key]
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            return 0.0
        value = 0.0
        try:
            proc = subprocess.run(
                [
                    ffprobe, "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", str(video),
                ],
                capture_output=True, text=True, timeout=20, check=False,
                creationflags=_NO_WINDOW,
            )
            value = float((proc.stdout or "").strip().splitlines()[0])
        except Exception:  # noqa: BLE001
            value = 0.0
        self._duration_cache[key] = value
        return value

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = int(round(seconds))
        minutes, secs = divmod(total, 60)
        return f"{minutes}:{secs:02d}"

    def _preview_play(self) -> None:
        video = self._preview_current
        if video is None or not video.is_file():
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(video))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(video)])
            else:
                subprocess.Popen(["xdg-open", str(video)])
        except Exception as exc:  # noqa: BLE001
            ffplay = shutil.which("ffplay")
            if ffplay:
                try:
                    subprocess.Popen(
                        [ffplay, "-autoexit", "-loglevel", "quiet", str(video)],
                        creationflags=_NO_WINDOW,
                    )
                    return
                except Exception:  # noqa: BLE001
                    pass
            self._append_log(f"[aviso] No se pudo reproducir el vídeo: {exc}")
            messagebox.showwarning(
                "No se pudo reproducir",
                f"No se pudo abrir el reproductor del sistema.\n\nAbre el archivo manualmente:\n{video}",
                parent=self._dialog_parent(),
            )

    def _preview_open_folder(self) -> None:
        video = self._preview_current
        if video is not None and video.exists():
            self._reveal_in_folder(video)
        else:
            self._open_folder(self.base / "output")

    def _preview_copy_metadata(self) -> None:
        video = self._preview_current
        if video is None:
            return
        txt_path = video.parent / "youtube.txt"
        text = ""
        if txt_path.is_file():
            try:
                text = txt_path.read_text(encoding="utf-8")
            except OSError:
                text = ""
        if not text:
            self._append_log("[aviso] Este vídeo no tiene youtube.txt.")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            self._append_log(f"Metadata de {video.parent.name} copiada al portapapeles.")
            self.status_var.set("Metadata copiada al portapapeles.")
        except tk.TclError as exc:
            self._append_log(f"[aviso] No se pudo copiar la metadata: {exc}")

    def _preview_upload(self) -> None:
        video = self._preview_current
        if video is not None:
            self._start_upload(video)

    def _preview_open_youtube(self) -> None:
        if self._preview_yt_url:
            try:
                webbrowser.open(self._preview_yt_url)
            except Exception as exc:  # noqa: BLE001
                self._append_log(f"[aviso] No se pudo abrir el navegador: {exc}")

    # -------------------------------------------------------------------- ayuda
    def _open_help(self, section: str | None = None, _event=None) -> None:
        win = self._help_win
        if win is not None:
            try:
                if win.winfo_exists():
                    win.deiconify()
                    win.lift()
                    win.focus_set()
                    self._select_help_section(section)
                    return
            except tk.TclError:
                pass
        self._help_win = None
        win = tk.Toplevel(self.root)
        self._help_win = win
        win.title(help_text.HELP_TITLE)
        win.configure(bg=COLORS["bg"])
        win.geometry("1000x680")
        win.minsize(880, 580)
        self._apply_icon_to(win)
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(0, weight=1)

        left = ttk.Frame(win, style="App.TFrame", padding=(12, 12, 6, 12))
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_rowconfigure(1, weight=1)
        ttk.Label(left, text="Temas de ayuda", style="Status.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )
        self._help_list = tk.Listbox(
            left, width=32, activestyle="none", exportselection=False,
            font=(UI_FAMILY, 10), relief="flat", highlightthickness=2,
            highlightbackground=COLORS["border"], highlightcolor=COLORS["border"],
            selectbackground=COLORS["select_bg"], selectforeground=COLORS["select_fg"],
            bg=COLORS["input_bg"], fg=COLORS["input_fg"],
        )
        self._help_list.grid(row=1, column=0, sticky="nsew")
        self._help_headings = [heading for heading, _ in help_text.HELP_SECTIONS]
        for heading in self._help_headings:
            self._help_list.insert("end", heading)
        self._help_list.bind("<<ListboxSelect>>", lambda _e: self._on_help_select())
        ttk.Button(left, text="Cerrar", style="Small.TButton", command=self._close_help).grid(
            row=2, column=0, sticky="w", pady=(8, 0)
        )

        right = ttk.Frame(win, style="App.TFrame", padding=(6, 12, 12, 12))
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(0, weight=1)
        text_wrap = ttk.Frame(right, style="Card.TFrame")
        text_wrap.grid(row=0, column=0, sticky="nsew")
        text_wrap.grid_columnconfigure(0, weight=1)
        text_wrap.grid_rowconfigure(0, weight=1)
        self._help_text = tk.Text(
            text_wrap, wrap="word", relief="flat", font=(UI_FAMILY, 10),
            bg=COLORS["input_bg"], fg=COLORS["input_fg"], padx=20, pady=16, spacing1=3, spacing3=7,
            state="disabled", cursor="arrow", highlightthickness=2,
            highlightbackground=COLORS["border"], selectbackground=COLORS["select_text"],
        )
        self._help_text.grid(row=0, column=0, sticky="nsew")
        help_scroll = ttk.Scrollbar(text_wrap, orient="vertical", command=self._help_text.yview)
        help_scroll.grid(row=0, column=1, sticky="ns")
        self._help_text.configure(yscrollcommand=help_scroll.set)
        self._help_text.tag_configure(
            "h1", font=self._heading_font(18), foreground=COLORS["help_h1"], spacing3=8
        )
        self._help_text.tag_configure(
            "h2", font=self._heading_font(11), foreground=COLORS["accent"],
            spacing1=12, spacing3=6,
        )
        self._help_text.tag_configure(
            "body", font=(UI_FAMILY, 10), foreground=COLORS["ink"], lmargin2=0,
        )
        ttk.Label(
            right,
            text=f"{APP_TITLE} {APP_VERSION} · Pulsa F1 para volver a abrir esta ayuda · Esc para cerrarla",
            style="Status.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))
        win.protocol("WM_DELETE_WINDOW", self._close_help)
        win.bind("<Escape>", lambda _e: self._close_help())
        self._select_help_section(section)

    def _select_help_section(self, section: str | None) -> None:
        lb = self._help_list
        if lb is None or not self._help_headings:
            return
        try:
            idx = self._help_headings.index(section) if section in self._help_headings else 0
        except ValueError:
            idx = 0
        lb.selection_clear(0, "end")
        lb.selection_set(idx)
        lb.activate(idx)
        lb.see(idx)
        self._show_help_index(idx)

    def _on_help_select(self) -> None:
        lb = self._help_list
        if lb is None:
            return
        sel = lb.curselection()
        if sel:
            self._show_help_index(int(sel[0]))

    def _show_help_index(self, idx: int) -> None:
        widget = self._help_text
        if widget is None or not (0 <= idx < len(help_text.HELP_SECTIONS)):
            return
        heading, body = help_text.HELP_SECTIONS[idx]
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", help_text.HELP_TITLE + "\n", "h1")
        widget.insert("end", help_text.HELP_INTRO + "\n\n", "body")
        widget.insert("end", heading + "\n", "h2")
        widget.insert("end", body.strip() + "\n", "body")
        widget.configure(state="disabled")
        widget.yview_moveto(0)

    def _close_help(self) -> None:
        win = self._help_win
        self._help_win = None
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass

    def _toggle_help(self, _event=None) -> str:
        win = self._help_win
        try:
            if win is not None and win.winfo_exists():
                self._close_help()
                return "break"
        except tk.TclError:
            pass
        self._open_help()
        return "break"

    def _apply_icon_to(self, window: tk.Toplevel) -> None:
        for base in (bundle_dir(), data_dir()):
            icon = base / "assets" / "app_icon.ico"
            if icon.is_file():
                try:
                    window.iconbitmap(default=str(icon))
                except tk.TclError:
                    pass
                return

    def _on_close(self) -> None:
        if self._running:
            if not messagebox.askokcancel(
                "Salir",
                "Hay una generación en curso. Si cierras ahora se interrumpirá.\n¿Seguro que quieres salir?",
                parent=self.root,
            ):
                return
            # Da un instante al worker para matar FFmpeg antes de cerrar.
            self._persist_state()
            self._cancel_event.set()
            self.status_var.set("Cancelando la generación antes de salir…")
            self.root.after(700, self.root.destroy)
            return
        if self._uploading:
            if not messagebox.askokcancel(
                "Salir",
                "Hay una subida a YouTube en curso. Si cierras ahora se interrumpirá.\n¿Seguro que quieres salir?",
                parent=self.root,
            ):
                return
        self._persist_state()
        self.root.destroy()


def _self_test() -> int:
    base = ensure_user_data()
    ok = True
    lines: list[str] = []

    def emit(line: str) -> None:
        lines.append(line)
        if sys.stdout is not None:
            try:
                print(line)
            except Exception:  # noqa: BLE001
                pass

    emit(f"{APP_TITLE} GUI {APP_VERSION}")
    emit(f"data_dir: {base}")
    emit(f"python: {sys.version.split()[0]} frozen={getattr(sys, 'frozen', False)}")
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        emit(f"{tool}: {path or 'NO ENCONTRADO'}")
        ok = ok and bool(path)
    profiles = sorted(p.stem for p in (base / "profiles").glob("*.json"))
    emit(f"perfiles: {profiles}")
    ok = ok and bool(profiles)
    try:
        probe = base / ".escritura_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        emit(f"escritura en data_dir: OK")
    except Exception as exc:  # noqa: BLE001
        emit(f"escritura en data_dir: ERROR {exc}")
        ok = False
    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        emit(f"tk: {tk.TkVersion} (Tcl {tk.TclVersion})")
        root.destroy()
    except Exception as exc:  # noqa: BLE001
        emit(f"tk: ERROR {type(exc).__name__}: {exc}")
        ok = False
    try:
        import edge_tts  # noqa: F401
        import dotenv  # noqa: F401
        import PIL  # noqa: F401
        import requests  # noqa: F401

        emit("dependencias python: edge_tts, dotenv, PIL, requests OK")
    except Exception as exc:  # noqa: BLE001
        emit(f"dependencias python: ERROR {exc}")
        ok = False
    try:
        import help_text  # noqa: F401
        import youtube_uploader  # noqa: F401

        status = youtube_uploader.connection_status(base)
        emit(
            "modulos de ayuda y YouTube: OK "
            f"(credenciales={'si' if status['configured'] else 'no'}, "
            f"conectado={'si' if status['connected'] else 'no'})"
        )
    except Exception as exc:  # noqa: BLE001
        emit(f"modulos de ayuda y YouTube: ERROR {exc}")
        ok = False
    emit("resultado: " + ("OK" if ok else "CON ERRORES"))
    try:
        (base / "self_test.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        emit(f"informe: {base / 'self_test.txt'}")
    except Exception:  # noqa: BLE001
        pass
    return 0 if ok else 1


def _run_script_cli(script_arg: str) -> int:
    """Ejecuta el pipeline completo para un guion (útil para automatizar el .exe)."""
    base = ensure_user_data()
    log_path = base / "cli_run.log"
    buffer = io.StringIO()
    code = 0
    try:
        script_path = Path(script_arg).expanduser()
        if not script_path.is_absolute():
            candidate = base / script_path
            if candidate.exists() or not script_path.exists():
                script_path = candidate
        with redirect_stdout(buffer), redirect_stderr(buffer):
            asyncio.run(pipeline.build_video(script_path))
    except Exception:  # noqa: BLE001
        buffer.write("\n" + traceback.format_exc())
        code = 1
    try:
        log_path.write_text(buffer.getvalue(), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if sys.stdout is not None:
        try:
            print(buffer.getvalue())
        except Exception:  # noqa: BLE001
            pass
    return code


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--help" in args or "-h" in args:
        if sys.stdout is not None:
            print("Uso: gui_app.py [--self-test] [--run-script <guion.json>]")
        return 0
    if "--self-test" in args:
        return _self_test()
    if "--run-script" in args:
        idx = args.index("--run-script")
        if idx + 1 >= len(args):
            return 2
        return _run_script_cli(args[idx + 1])

    ensure_user_data()
    root = tk.Tk()
    app = VideoFactoryApp(root)
    root.report_callback_exception = app._on_tk_exception
    root.mainloop()
    return 0


def _run_entry() -> int:
    """Arranque con informe visible incluso cuando el .exe no tiene consola."""
    try:
        return main()
    except Exception:  # noqa: BLE001
        detail = traceback.format_exc()
        try:
            (data_dir() / "error_inicio.txt").write_text(detail, encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        if sys.platform.startswith("win"):
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
                    0,
                    "No se pudo iniciar VIDEOFACTORY:\n\n" + detail[-1500:],
                    APP_TITLE,
                    0x10,
                )
            except Exception:  # noqa: BLE001
                pass
        return 1


if __name__ == "__main__":
    raise SystemExit(_run_entry())
