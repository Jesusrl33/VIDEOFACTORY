"""Genera los fondos «Aero 2008» del tema aero de VIDEOFACTORY.

Uso:  .\\.venv\\Scripts\\python.exe assets\\theme\\generar_fondos.py

Crea assets/theme/aero_fondo.png (1920x1080): degradado azul profundo con un
brillo blanco arriba a la izquierda, franjas diagonales satinadas y bokeh suave,
imitando los papeles pintados de Windows Vista/7.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1920, 1080
OUT = Path(__file__).resolve().parent / "aero_fondo.png"
RNG = np.random.default_rng(2008)


def _lerp(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, ...]:
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _base_gradient() -> np.ndarray:
    # De azul claro arriba a azul marino abajo, con un sesgo diagonal.
    top = (54, 140, 220)
    bottom = (7, 38, 92)
    ys = np.linspace(0.0, 1.0, H)[:, None]
    xs = np.linspace(0.0, 1.0, W)[None, :]
    t = np.clip(ys * 0.85 + xs * 0.15, 0.0, 1.0)
    t = t ** 1.15
    img = np.zeros((H, W, 3), dtype=np.float32)
    for ch in range(3):
        img[..., ch] = top[ch] + (bottom[ch] - top[ch]) * t
    return img


def _add_bloom(img: np.ndarray) -> np.ndarray:
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W * 0.2, H * 0.12
    dist = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2) / (W * 0.55)
    glow = np.clip(1.0 - dist, 0.0, 1.0) ** 2.2
    return img + glow[..., None] * np.array([235, 245, 255], dtype=np.float32) * 0.75


def _add_streaks(img: np.ndarray) -> np.ndarray:
    layer = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(layer)
    for k in range(4):
        y0 = -H * 0.3 + k * H * 0.38
        width = H * (0.13 + 0.05 * k)
        offset = W * (0.05 + 0.17 * k)
        pts = [
            (offset - W * 0.7, y0),
            (offset + W * 0.1, y0 - H * 0.25),
            (offset + W * 0.55, y0 + width - H * 0.25),
            (offset - W * 0.25, y0 + width),
        ]
        draw.polygon(pts, fill=110 if k % 2 == 0 else 70)
    streak = np.asarray(layer.filter(ImageFilter.GaussianBlur(60)), dtype=np.float32) / 255.0
    return img + streak[..., None] * np.array([200, 230, 255], dtype=np.float32) * 0.22


def _add_bokeh(img: np.ndarray) -> np.ndarray:
    for _ in range(28):
        r = RNG.uniform(18, 95)
        cx = RNG.uniform(-50, W + 50)
        cy = RNG.uniform(-50, H + 50)
        alpha = RNG.uniform(0.035, 0.13)
        color = (255, 255, 255) if RNG.random() < 0.7 else (170, 225, 255)
        layer = Image.new("L", (W, H), 0)
        draw = ImageDraw.Draw(layer)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=int(alpha * 255))
        soft = np.asarray(layer.filter(ImageFilter.GaussianBlur(r * 0.55)), dtype=np.float32) / 255.0
        img += soft[..., None] * np.array(color, dtype=np.float32)
    return img


def _add_vignette(img: np.ndarray) -> np.ndarray:
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    nx = (xs - W / 2) / (W / 2)
    ny = (ys - H / 2) / (H / 2)
    v = np.clip(np.sqrt(nx ** 2 + ny ** 2) - 0.55, 0.0, 1.0) * 0.28
    return img * (1.0 - v[..., None])


def main() -> None:
    img = _base_gradient()
    img = _add_bloom(img)
    img = _add_streaks(img)
    img = _add_bokeh(img)
    img = _add_vignette(img)
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")
    out = out.filter(ImageFilter.SMOOTH)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.save(OUT, optimize=True)
    print(f"guardado: {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
