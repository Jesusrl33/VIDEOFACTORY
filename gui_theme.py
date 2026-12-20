"""Temas visuales, fuentes y widgets de cristal de VIDEOFACTORY.

Aquí viven la paleta de cada tema, la detección de fuentes instaladas, la
carga de fuentes incluidas y los controles dibujados a mano (GlassButton).
`gui_app` importa este módulo y comparte los mismos objetos (COLORS se muta
en caliente al cambiar de tema).
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk

from paths import bundle_dir, data_dir


# Familias tipográficas (se detectan al arrancar según las fuentes instaladas)
UI_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"
DISPLAY_FAMILY = "Bahnschrift"  # títulos del tema aero (se cambia si carga D3 Globalism)
WALLPAPER_NAME = "aero_fondo.png"

# Temas visuales. Mismo conjunto de claves en ambos para poder cambiar en caliente.
THEMES: dict[str, dict[str, str]] = {
    # Claro: inspirado en «Pixel UI» (papel cálido, bordes gruesos, azul real).
    "pixel": {
        "label": "claro (píxel)",
        "bg": "#E7E3D8",
        "card": "#F7F4EC",
        "border": "#17181C",
        "border_soft": "#B5B0A2",
        "ink": "#17181C",
        "muted": "#5D5B54",
        "info_fg": "#2B50D8",
        "header": "#F7F4EC",
        "header_sub": "#5D5B54",
        "header_border": "#17181C",
        "title": "#17181C",
        "badge_bg": "#2B50D8",
        "badge_fg": "#FFFFFF",
        "header_btn_bg": "#2B50D8",
        "header_btn_hover": "#1E3DB3",
        "header_btn_fg": "#FFFFFF",
        "header_btn_border": "#17181C",
        "accent": "#2B50D8",
        "accent_hover": "#1F3DB5",
        "accent_fg": "#FFFFFF",
        "accent_disabled": "#A9B6E8",
        "accent_disabled_fg": "#EEF1FB",
        "secondary_bg": "#DDD9CD",
        "secondary_hover": "#CBC6B8",
        "secondary_fg": "#17181C",
        "secondary_border": "#17181C",
        "clear_hover_bg": "#F6DCD6",
        "clear_hover_fg": "#A4261B",
        "danger": "#C0392B",
        "input_bg": "#FFFFFF",
        "input_fg": "#17181C",
        "readonly_bg": "#EFECE3",
        "select_bg": "#2B50D8",
        "select_fg": "#FFFFFF",
        "select_text": "#B9CCFF",
        "log_bg": "#141518",
        "log_fg": "#E9E6DA",
        "log_border": "#17181C",
        "thumb_bg": "#D7D2C4",
        "disabled_fg": "#9A978D",
        "trough": "#CFCBBE",
        "help_h1": "#17181C",
    },
    # Oscuro: inspirado en la pantalla CRT azul con fósforo amarillo.
    "crt": {
        "label": "oscuro (CRT)",
        "bg": "#070F4A",
        "card": "#0E1B7A",
        "border": "#5B72F5",
        "border_soft": "#2B3DB8",
        "ink": "#FFF3C4",
        "muted": "#AEB9F2",
        "info_fg": "#FFD84D",
        "header": "#050A33",
        "header_sub": "#AEB9F2",
        "header_border": "#5B72F5",
        "title": "#FFD84D",
        "badge_bg": "#FFD84D",
        "badge_fg": "#0A1040",
        "header_btn_bg": "#1628A8",
        "header_btn_hover": "#2338CC",
        "header_btn_fg": "#FFF3C4",
        "header_btn_border": "#5B72F5",
        "accent": "#FFD84D",
        "accent_hover": "#FFE680",
        "accent_fg": "#0A1040",
        "accent_disabled": "#6E6740",
        "accent_disabled_fg": "#B9B38F",
        "secondary_bg": "#1828A0",
        "secondary_hover": "#2336BE",
        "secondary_fg": "#FFF3C4",
        "secondary_border": "#5B72F5",
        "clear_hover_bg": "#4A1830",
        "clear_hover_fg": "#FFB3B3",
        "danger": "#FF8A8A",
        "input_bg": "#060E45",
        "input_fg": "#FFF3C4",
        "readonly_bg": "#0A1560",
        "select_bg": "#FFD84D",
        "select_fg": "#0A1040",
        "select_text": "#3349D8",
        "log_bg": "#030826",
        "log_fg": "#FFE066",
        "log_border": "#5B72F5",
        "thumb_bg": "#030826",
        "disabled_fg": "#6F79B8",
        "trough": "#1B2BA8",
        "help_h1": "#FFD84D",
    },
    # Cristal: inspirado en las skins «crystal core» de Winamp (azul hielo,
    # brillos, tarjetas redondeadas). Tk no tiene transparencia real: se simula
    # con colores claros tipo vidrio sobre un fondo azul gélido.
    "crystal": {
        "label": "cristal (azul hielo)",
        "bg": "#D6E9F8",
        "card": "#F4FAFF",
        "border": "#8CBDE3",
        "border_soft": "#C3DDF0",
        "ink": "#0F3557",
        "muted": "#5C82A0",
        "info_fg": "#1C6DB3",
        "header": "#1F6FB2",
        "header_sub": "#D8ECFA",
        "header_border": "#BEE0F5",
        "title": "#FFFFFF",
        "badge_bg": "#FFFFFF",
        "badge_fg": "#1F6FB2",
        "header_btn_bg": "#3D93D4",
        "header_btn_hover": "#2E80BD",
        "header_btn_fg": "#FFFFFF",
        "header_btn_border": "#CFE8FA",
        "accent": "#2E86C9",
        "accent_hover": "#1E6EA8",
        "accent_fg": "#FFFFFF",
        "accent_disabled": "#A9CBE5",
        "accent_disabled_fg": "#EDF6FD",
        "secondary_bg": "#DCEBF8",
        "secondary_hover": "#C4DDF1",
        "secondary_fg": "#0F3557",
        "secondary_border": "#8CBDE3",
        "clear_hover_bg": "#E1F1FC",
        "clear_hover_fg": "#1C6DB3",
        "danger": "#C0392B",
        "input_bg": "#FFFFFF",
        "input_fg": "#0F3557",
        "readonly_bg": "#E7F1FA",
        "select_bg": "#2E86C9",
        "select_fg": "#FFFFFF",
        "select_text": "#BBD9F2",
        "log_bg": "#0B2F4E",
        "log_fg": "#CFE9FB",
        "log_border": "#8CBDE3",
        "thumb_bg": "#CFE4F3",
        "disabled_fg": "#8FA9BE",
        "trough": "#C2DAEC",
        "help_h1": "#0F3557",
    },
    # Aero: inspirado en Windows Vista/7 (2008): azul brillante, cristal y brillos.
    "aero": {
        "label": "aero (2008)",
        "bg": "#1D5B97",
        "card": "#E3F0FA",
        "border": "#9CC4E4",
        "border_soft": "#C6DEF0",
        "ink": "#0E3252",
        "muted": "#557692",
        "info_fg": "#0F5C9E",
        "header": "#17497F",
        "header_sub": "#CFE6F8",
        "header_border": "#8FC2E8",
        "title": "#FFFFFF",
        "badge_bg": "#FFFFFF",
        "badge_fg": "#17497F",
        "header_btn_bg": "#3C89C6",
        "header_btn_hover": "#2A74AF",
        "header_btn_fg": "#FFFFFF",
        "header_btn_border": "#CFE8FA",
        "accent": "#2F7FC1",
        "accent_hover": "#1F66A4",
        "accent_fg": "#FFFFFF",
        "accent_disabled": "#A7C8E2",
        "accent_disabled_fg": "#EDF6FD",
        "secondary_bg": "#D4E8F7",
        "secondary_hover": "#B9D7EE",
        "secondary_fg": "#0E3252",
        "secondary_border": "#8FB9DA",
        "clear_hover_bg": "#E6F3FC",
        "clear_hover_fg": "#0F5C9E",
        "danger": "#B4372A",
        "input_bg": "#F8FCFF",
        "input_fg": "#0E3252",
        "readonly_bg": "#E8F2FB",
        "select_bg": "#2F7FC1",
        "select_fg": "#FFFFFF",
        "select_text": "#BEDCF2",
        "log_bg": "#0C3151",
        "log_fg": "#D6EDFC",
        "log_border": "#9CC4E4",
        "thumb_bg": "#C9E0F2",
        "disabled_fg": "#8CA8BF",
        "trough": "#C2DAEC",
        "help_h1": "#0E3252",
    },
}

# Orden del botón de tema del encabezado (ciclo).
THEME_ORDER = ["pixel", "crt", "crystal", "aero"]

# Paleta activa (se rellena con el tema elegido al arrancar).
COLORS: dict[str, str] = dict(THEMES["pixel"])


def _hex_rgb(value: str) -> tuple[int, int, int]:
    raw = str(value).lstrip("#")
    return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))


def _load_bundled_fonts() -> list[str]:
    """Carga en el proceso las fuentes de assets/fonts sin instalarlas en Windows."""
    loaded: list[str] = []
    if not sys.platform.startswith("win"):
        return loaded
    fonts_dir = None
    for base in (bundle_dir(), data_dir()):
        candidate = base / "assets" / "fonts"
        if candidate.is_dir():
            fonts_dir = candidate
            break
    if fonts_dir is None:
        return loaded
    try:
        import ctypes

        for font_file in sorted(fonts_dir.rglob("*.ttf")):
            if ctypes.windll.gdi32.AddFontResourceExW(str(font_file), 0x10, 0):
                loaded.append(font_file.name)
    except Exception:  # noqa: BLE001 - sin fuentes se usan las del sistema
        pass
    return loaded


LOADED_FONTS = _load_bundled_fonts()


def _theme_asset(name: str) -> Path | None:
    """Ruta de un recurso visual del tema (assets/theme) empaquetado o en el repo."""
    for base in (bundle_dir(), data_dir()):
        path = base / "assets" / "theme" / name
        if path.is_file():
            return path
    return None


def detect_fonts(root: tk.Misc) -> None:
    global UI_FAMILY, MONO_FAMILY, DISPLAY_FAMILY
    try:
        families = set(tkfont.families(root))
    except Exception:  # noqa: BLE001
        families = set()
    for candidate in ("Cascadia Mono", "Consolas", "Lucida Console", "Courier New"):
        if candidate in families:
            MONO_FAMILY = candidate
            break
    for candidate in ("Segoe UI", "Tahoma", "Arial"):
        if candidate in families:
            UI_FAMILY = candidate
            break
    for candidate in ("D3 Globalism", "Bahnschrift", "Segoe UI"):
        if candidate in families:
            DISPLAY_FAMILY = candidate
            break


# Caché de imágenes de botones de cristal: clave -> (PhotoImage, color de texto)
_BUTTON_CACHE: dict[tuple, tuple[ImageTk.PhotoImage, str]] = {}


def _mix_color(color: str, target: str, t: float) -> tuple[int, int, int]:
    a = _hex_rgb(color)
    b = _hex_rgb(target)
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


class GlassButton(tk.Canvas):
    """Botón redondeado con brillo «Aero», dibujado en un Canvas.

    Mantiene una API compatible con lo que la app usa de los botones ttk:
    `state(["disabled"])` / `state(["!disabled"])`, `invoke()` y `cget("text")`.
    """

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command=None,
        *,
        variant: str = "primary",
        font: tuple | None = None,
        padx: int = 20,
        pady: int = 8,
        radius: int | None = None,
        bg: str | None = None,
    ):
        self._text = text
        self._command = command
        self._variant = variant
        self._font = font or (UI_FAMILY, 10, "bold")
        self._padx = padx
        self._pady = pady
        self._radius = radius
        self._disabled = False
        self._hover = False
        self._pressed = False
        self._photo: ImageTk.PhotoImage | None = None
        bg = bg or str(parent.cget("background"))
        self._font_obj = tkfont.Font(font=font)
        width = self._font_obj.measure(text) + 2 * padx
        height = self._font_obj.metrics("linespace") + 2 * pady
        super().__init__(
            parent, width=width, height=height, bg=bg, bd=0,
            highlightthickness=0, takefocus=1, cursor="hand2",
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", lambda _e: self.invoke())
        self.bind("<space>", lambda _e: self.invoke())
        self._draw()

    # --- API compatible con ttk.Button (lo que usa la app) ---
    def cget(self, key: str):
        if key == "text":
            return self._text
        return super().cget(key)

    def configure(self, cnf=None, **kw):  # type: ignore[override]
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._draw()
        if "state" in kw:
            state = kw.pop("state")
            self.state(["disabled"] if state == "disabled" else ["!disabled"])
        return super().configure(cnf, **kw)

    config = configure

    def state(self, states=None):
        if states is None:
            return ["disabled"] if self._disabled else ["!disabled"]
        for item in states:
            if item == "disabled":
                self._disabled = True
            elif item == "!disabled":
                self._disabled = False
        self._draw()
        return []

    def invoke(self) -> None:
        if not self._disabled and self._command is not None:
            self._command()

    # --- dibujo ---
    def _button_image(self) -> tuple[ImageTk.PhotoImage, str]:
        c = COLORS
        w = int(self.cget("width"))
        h = int(self.cget("height"))
        key = (
            COLORS["label"], w, h, self._variant,
            self._disabled, self._hover, self._pressed,
        )
        cached = _BUTTON_CACHE.get(key)
        if cached is not None:
            return cached
        if self._variant == "header":
            base, border, fg = c["header_btn_bg"], c["header_btn_border"], c["header_btn_fg"]
        elif self._variant == "primary":
            base, border, fg = c["accent"], c["border"], c["accent_fg"]
        else:
            base, border, fg = c["secondary_bg"], c["secondary_border"], c["secondary_fg"]
        if self._disabled:
            base = c["accent_disabled"] if self._variant == "primary" else c["readonly_bg"]
            border = c["border_soft"]
            fg = c["accent_disabled_fg"] if self._variant == "primary" else c["disabled_fg"]
        elif self._pressed:
            base = "#" + "".join(f"{v:02X}" for v in _mix_color(base, "#000000", 0.2))
        elif self._hover:
            base = "#" + "".join(f"{v:02X}" for v in _mix_color(base, "#FFFFFF", 0.18))

        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        radius = self._radius if self._radius is not None else max(6, h // 2 - 1)
        top = _mix_color(base, "#FFFFFF", 0.32)
        mid = _hex_rgb(base)
        bottom = _mix_color(base, "#0A2A4A", 0.18)
        half = max(1, h // 2)
        for y in range(h):
            if y < half:
                t = y / half
                col = tuple(round(a + (b - a) * t) for a, b in zip(top, mid))
            else:
                t = (y - half) / max(1, h - half - 1)
                col = tuple(round(a + (b - a) * t) for a, b in zip(mid, bottom))
            draw.line([(0, y), (w, y)], fill=(*col, 255))
        gloss_h = max(3, int(h * 0.38))
        for y in range(gloss_h):
            alpha = int(70 * (1 - y / gloss_h) ** 1.6)
            draw.line([(0, y), (w, y)], fill=(255, 255, 255, alpha))
        draw.rounded_rectangle(
            (0, 0, w - 1, h - 1), radius=radius, outline=(*_hex_rgb(border), 255), width=1
        )
        draw.rounded_rectangle(
            (1, 1, w - 2, h - 2), radius=max(1, radius - 1),
            outline=(255, 255, 255, 120), width=1,
        )
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
        img.putalpha(mask)
        photo = ImageTk.PhotoImage(img)
        _BUTTON_CACHE[key] = (photo, fg)
        return photo, fg

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        photo, fg = self._button_image()
        self._photo = photo
        w = int(self.cget("width"))
        h = int(self.cget("height"))
        self.create_image(0, 0, anchor="nw", image=photo)
        cx = w // 2
        cy = h // 2 + (1 if self._pressed else 0)
        shadow = "#" + "".join(f"{v:02X}" for v in _mix_color(fg, "#000000", 0.55))
        self.create_text(cx, cy + 1, text=self._text, fill=shadow, font=self._font)
        self.create_text(cx, cy, text=self._text, fill=fg, font=self._font)

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event=None) -> None:
        if self._disabled:
            return
        self._pressed = True
        self._draw()

    def _on_release(self, _event=None) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and not self._disabled:
            self.invoke()
