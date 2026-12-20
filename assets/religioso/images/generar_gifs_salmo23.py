#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Salmo 23 · 12 GIFs verticales 1080x1920 (bucles suaves y atmosféricos).
Un GIF por escena del guion, con exactamente los nombres de "image_file".

Uso:
    python generar_gifs_salmo23.py                       # todos
    python generar_gifs_salmo23.py --only 1,2,3          # solo algunas escenas
    python generar_gifs_salmo23.py --png                 # vista previa rápida (PNG)
    python generar_gifs_salmo23.py --out assets/religioso/images --frames 30

Requisitos: pip install pillow numpy
"""
import argparse
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT_W, OUT_H = 1080, 1920
SCALE = 2                         # se calcula a media resolución y se escala x2
W, H = OUT_W // SCALE, OUT_H // SCALE
TAU = 2 * math.pi
N = 30                            # frames por bucle
FRAME_MS = 66                     # ~15 fps
DITHER = 3                        # 3 = Floyd-Steinberg (quita las bandas de color); 0 = GIF más ligero
DITHER_SCENES = {2, 3, 4, 6, 8, 9, 11, 12}   # escenas con cielos grandes y degradados

YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)
U, V = XX / W, YY / H
XS = np.arange(W, dtype=np.float32) / W


# =============================================================== utilidades
def C(r, g, b):
    return np.array([r, g, b], np.float32) / 255.0


def F(r, g, b):
    return np.array([r, g, b], np.float32)


def a3(a):
    return a[..., None]


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def vgrad(stops):
    pos = [s[0] for s in stops]
    out = np.zeros((H, W, 3), np.float32)
    for c in range(3):
        vals = [s[1][c] / 255.0 for s in stops]
        out[..., c] = np.interp(V[:, 0], pos, vals)[:, None]
    return out


def blend(img, col, alpha):
    al = a3(alpha)
    return img * (1 - al) + col * al


def vignette(img, k=0.8):
    v = 1 - k * ((U - 0.5) ** 2 * 1.3 + (V - 0.5) ** 2 * 0.7)
    return img * a3(np.clip(v, 0.3, 1))


def rect_mask(x0, x1, y0, y1, aa=1.2):
    mx = np.clip((XX - x0) / aa + .5, 0, 1) * np.clip((x1 - XX) / aa + .5, 0, 1)
    my = np.clip((YY - y0) / aa + .5, 0, 1) * np.clip((y1 - YY) / aa + .5, 0, 1)
    return mx * my


def field(ph, seed, kx=(1.5, 7), ky=(2, 8), n=8):
    """Campo suave periódico en el tiempo (nubes, niebla, olas de viento)."""
    r = np.random.default_rng(seed)
    acc = np.zeros((H, W), np.float32)
    tot = 0.0
    for i in range(n):
        kxi, kyi = r.uniform(*kx), r.uniform(*ky)
        m = int(r.choice([-2, -1, 1, 2]))
        p = r.uniform(0, TAU)
        a = 1 / (1 + 0.35 * i)
        acc += a * np.sin(TAU * (kxi * U + kyi * V * 0.5) + p + TAU * m * ph)
        tot += a
    return 0.5 + 0.5 * acc / tot


def ridge(base, amp, seed, n=5, f0=1.2):
    r = np.random.default_rng(seed)
    y = np.zeros(W, np.float32)
    for i in range(n):
        y += amp / (1 + i) ** 1.15 * np.sin(TAU * (f0 * (i + 1) * XS) + r.uniform(0, TAU))
    return base * H + y


def fill_ridge(img, prof, top, bot, depth=0.25, aa=1.0):
    t = a3(np.clip((YY - prof[None, :]) / (H * depth), 0, 1))
    col = top * (1 - t) + bot * t
    al = a3(np.clip(YY - prof[None, :] + aa, 0, 1))
    return img * (1 - al) + col * al


def mist(img, ph, seed, y0, y1, color, gain, kx=(0.6, 1.6)):
    mid = (y0 + y1) / 2
    bump = smoothstep(y0, mid, V) * (1 - smoothstep(mid, y1, V))
    band = smoothstep(.35, .8, field(ph, seed, kx, (9, 18)))
    return blend(img, color, band * bump * gain)


def god_rays(ph, cx, cy, n=14, power=4, fall=1.2, k=1):
    n = max(6, (n // 4) * 2)
    ang = np.arctan2(XX - cx, (YY - cy) * 1.0 + 1e-3)
    r = (0.5 + 0.5 * np.sin(ang * n + TAU * k * ph)) ** power
    dist = np.sqrt((XX - cx) ** 2 + (YY - cy) ** 2) / H
    return r * np.exp(-dist * fall) * smoothstep(0.03, 0.18, dist)


def motes(ph, seed, n, x_rng, y_rng, color, gain=1.0, sz=(1.2, 3.0), amp=14, blur=1.0):
    """Motas de luz/polvo que flotan en pequeños bucles."""
    r = np.random.default_rng(seed)
    x0, y0 = r.uniform(*x_rng, n), r.uniform(*y_rng, n)
    m, k = r.integers(1, 4, n), r.integers(1, 3, n)
    p, tw, s = r.uniform(0, TAU, n), r.uniform(0, TAU, n), r.uniform(*sz, n)
    im = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(im)
    for i in range(n):
        x = x0[i] + amp * math.sin(TAU * m[i] * ph + p[i])
        y = y0[i] + amp * 0.7 * math.sin(TAU * k[i] * ph + tw[i])
        a = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(TAU * m[i] * ph + tw[i]))
        d.ellipse([x - s[i], y - s[i], x + s[i], y + s[i]], fill=int(255 * a))
    im = im.filter(ImageFilter.GaussianBlur(blur))
    return color * a3(np.asarray(im, np.float32) / 255.0) * gain


def blades(ph, seed, n, y0, y1, hmin, hmax, c_lo, c_hi, sway=6.0, ears=False,
           lean=3.0, wmax=2.2, km=1.5, ss=2):
    """Briznas de hierba o espigas con balanceo periódico. Devuelve (top, rgba)."""
    r = np.random.default_rng(seed)
    xs = r.uniform(-4, W + 4, n)
    ys = r.uniform(y0, y1, n)
    hr, ln = r.uniform(.7, 1.0, n), r.uniform(-lean, lean, n)
    p, cm = r.uniform(0, TAU, n), r.uniform(0, 1, n)
    top = int(max(0, y0 - hmax - 14))
    sh = H - top
    im = Image.new("RGBA", (W * ss, sh * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i in np.argsort(ys):
        dep = (ys[i] - y0) / max(1.0, (y1 - y0))
        h = (hmin + (hmax - hmin) * (0.3 + 0.7 * dep)) * hr[i]
        off = ln[i] + sway * (0.4 + 0.6 * dep) * math.sin(TAU * (xs[i] / W * km + ph) + p[i])
        w = wmax * (0.45 + 0.55 * dep)
        x, y = xs[i], ys[i] - top
        mx = x + off * 0.35
        tx = x + off
        ty = y - h
        col = (c_lo * (1 - cm[i]) + c_hi * cm[i]) * (0.6 + 0.4 * dep)
        fc = tuple(int(np.clip(v, 0, 1) * 255) for v in col) + (255,)
        pts = [(x - w, y), (mx - w * .6, y - h * .5), (tx, ty), (mx + w * .6, y - h * .5), (x + w, y)]
        d.polygon([(a * ss, b * ss) for a, b in pts], fill=fc)
        if ears:
            el = wmax * 5 * (0.6 + 0.4 * dep)
            d.ellipse([(tx - w * 1.5) * ss, (ty - el * .3) * ss, (tx + w * 1.5) * ss, (ty + el * .9) * ss], fill=fc)
    im = im.resize((W, sh), Image.LANCZOS)
    return top, np.asarray(im, np.float32) / 255.0


def over(img, top, arr, mult=None):
    al = arr[..., 3:4]
    if mult is not None:
        al = al * a3(mult[top:H])
    img[top:H] = img[top:H] * (1 - al) + arr[..., :3] * al
    return img


# ------------------------------------------------------------------ sprites
def sprite(w, h, draw, scale, angle=0.0, pivot=None, ss=4):
    im = Image.new("RGBA", (int(w * ss), int(h * ss)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    draw(d, lambda pts: [(x * ss, y * ss) for x, y in pts], ss)
    if angle:
        c = (pivot[0] * ss, pivot[1] * ss) if pivot else None
        im = im.rotate(angle, resample=Image.BICUBIC, center=c)
    return im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)


def blend_sprite(img, spr, cx, cy, ax=0.5, ay=0.5, gain=1.0):
    a = np.asarray(spr).astype(np.float32) / 255.0
    sh, sw = a.shape[:2]
    x0, y0 = int(round(cx - ax * sw)), int(round(cy - ay * sh))
    xs, ys = max(0, -x0), max(0, -y0)
    xe, ye = min(sw, W - x0), min(sh, H - y0)
    if xe <= xs or ye <= ys:
        return img
    reg = a[ys:ye, xs:xe]
    al = reg[..., 3:4] * gain
    dst = img[y0 + ys:y0 + ye, x0 + xs:x0 + xe]
    img[y0 + ys:y0 + ye, x0 + xs:x0 + xe] = dst * (1 - al) + reg[..., :3] * al
    return img


_CACHE = {}


def cached(key, fn):
    if key not in _CACHE:
        _CACHE[key] = fn()
    return _CACHE[key]


def _col(rgb, k=(1, 1, 1)):
    return tuple(int(min(255, rgb[i] * k[i])) for i in range(3)) + (255,)


def sheep_stand(k, scale, seed=0):
    def make():
        r = np.random.default_rng(seed)

        def draw(d, P, ss):
            for x in (62, 82, 128, 148):
                d.rectangle(P([(x, 100), (x + 9, 152)]), fill=_col((58, 48, 44), k))
            d.ellipse(P([(24, 26), (176, 124)]), fill=_col((196, 186, 170), k))
            for _ in range(24):
                a, rad = r.uniform(0, TAU), r.uniform(.2, 1.0)
                cx, cy = 100 + 66 * rad * math.cos(a), 74 + 36 * rad * math.sin(a)
                rr = r.uniform(15, 24)
                sh = 0.9 + 0.1 * (1 - (cy - 30) / 90)
                d.ellipse(P([(cx - rr, cy - rr), (cx + rr, cy + rr)]),
                          fill=_col((236 * sh, 228 * sh, 212 * sh), k))
            d.ellipse(P([(160, 56), (200, 106)]), fill=_col((62, 50, 46), k))
            d.ellipse(P([(150, 44), (178, 62)]), fill=_col((236, 228, 212), k))
            d.polygon(P([(166, 64), (148, 76), (164, 82)]), fill=_col((50, 40, 38), k))
        return sprite(220, 170, draw, scale)
    return cached(("sheep", k, scale, seed), make)


def sheep_lying(scale):
    def make():
        r = np.random.default_rng(4)

        def draw(d, P, ss):
            d.ellipse(P([(40, 90), (440, 330)]), fill=_col((190, 178, 160)))
            for _ in range(70):
                a, rad = r.uniform(0, TAU), math.sqrt(r.uniform(.05, 1.0))
                cx, cy = 240 + 190 * rad * math.cos(a), 205 + 105 * rad * math.sin(a)
                if cy > 300:
                    continue
                rr = r.uniform(26, 44)
                sh = 0.86 + 0.18 * (1 - (cy - 100) / 200)
                d.ellipse(P([(cx - rr, cy - rr), (cx + rr, cy + rr)]),
                          fill=_col((238 * sh, 230 * sh, 214 * sh)))
            for _ in range(14):
                cx, cy = r.uniform(80, 400), r.uniform(150, 290)
                d.ellipse(P([(cx - 9, cy - 9), (cx + 9, cy + 9)]), fill=_col((205, 194, 176)))
            d.ellipse(P([(318, 296), (398, 330)]), fill=_col((66, 54, 48)))   # patas
            d.ellipse(P([(262, 300), (332, 332)]), fill=_col((58, 48, 44)))
            d.ellipse(P([(340, 168), (452, 296)]), fill=_col((74, 60, 52)))   # cabeza
            d.ellipse(P([(396, 232), (456, 292)]), fill=_col((100, 82, 70)))  # hocico
            d.ellipse(P([(318, 184), (372, 216)]), fill=_col((58, 46, 40)))   # oreja
            d.ellipse(P([(350, 150), (410, 190)]), fill=_col((238, 230, 214)))  # copete
            d.arc(P([(384, 210), (416, 232)]), 10, 170, fill=_col((24, 18, 16)), width=int(3 * ss))
            d.ellipse(P([(442, 252), (448, 258)]), fill=_col((30, 22, 20)))
        return sprite(480, 350, draw, scale)
    return cached(("lying", scale), make)


def shepherd(color, scale):
    def make():
        def draw(d, P, ss):
            c = color + (255,)
            d.ellipse(P([(46, 34), (98, 86)]), fill=c)
            d.polygon(P([(44, 72), (100, 72), (116, 100), (124, 336), (22, 336), (32, 100)]), fill=c)
            d.line(P([(112, 52), (117, 336)]), fill=c, width=int(6 * ss))
            d.arc(P([(112, 30), (152, 70)]), 180, 360, fill=c, width=int(6 * ss))
            d.line(P([(92, 104), (113, 156)]), fill=c, width=int(11 * ss))
        return sprite(160, 350, draw, scale)
    return cached(("shep", color, scale), make)


def couple(color, scale):
    def make():
        def draw(d, P, ss):
            c = color + (255,)
            d.ellipse(P([(80, 40), (120, 80)]), fill=c)
            d.polygon(P([(76, 84), (124, 84), (150, 360), (50, 360)]), fill=c)
            d.ellipse(P([(196, 152), (226, 182)]), fill=c)
            d.polygon(P([(194, 186), (228, 186), (240, 360), (184, 360)]), fill=c)
            d.line(P([(122, 104), (186, 230)]), fill=c, width=int(11 * ss))
            d.line(P([(200, 200), (186, 232)]), fill=c, width=int(8 * ss))
        return sprite(290, 370, draw, scale)
    return cached(("couple", color, scale), make)


def staff(scale):
    def make():
        def draw(d, P, ss):
            pts = [(96 + (990 - y) * 0.004, y) for y in range(990, 150, -30)]
            for i in range(31):
                t = math.pi - i * (math.pi + 0.7) / 30
                pts.append((148 + 52 * math.cos(t), 130 - 52 * math.sin(t)))
            n = len(pts)
            for i in range(n - 1):
                w0 = 17 - 8 * (i / n)
                (x0, y0), (x1, y1) = pts[i], pts[i + 1]
                dx, dy = x1 - x0, y1 - y0
                L = math.hypot(dx, dy) or 1
                nx, ny = -dy / L, dx / L
                for off, wt, col in ((0, 1.0, (92, 62, 38)), (0.28, 0.4, (156, 110, 64)),
                                     (-0.32, 0.35, (58, 38, 22))):
                    ww = w0 * wt
                    cx0, cy0, cx1, cy1 = x0 + nx * w0 * off, y0 + ny * w0 * off, x1 + nx * w0 * off, y1 + ny * w0 * off
                    d.polygon(P([(cx0 + nx * ww, cy0 + ny * ww), (cx1 + nx * ww, cy1 + ny * ww),
                                 (cx1 - nx * ww, cy1 - ny * ww), (cx0 - nx * ww, cy0 - ny * ww)]),
                              fill=col + (255,))
            for ky in (330, 560, 760):
                d.ellipse(P([(86, ky - 9), (108, ky + 9)]), fill=(60, 40, 24, 255))
        return sprite(260, 1000, draw, scale)
    return cached(("staff", scale), make)


def goblet(scale):
    def make():
        def draw(d, P, ss):
            d.ellipse(P([(36, 196), (124, 214)]), fill=(255, 235, 210, 90))
            d.rectangle(P([(76, 128), (84, 204)]), fill=(255, 235, 210, 110))
            d.polygon(P([(26, 22), (134, 22), (122, 100), (80, 134), (38, 100)]), fill=(255, 240, 220, 60))
            d.polygon(P([(30, 30), (130, 30), (122, 98), (80, 130), (38, 98)]), fill=(110, 16, 30, 235))
            d.ellipse(P([(22, 14), (138, 40)]), fill=(150, 26, 40, 255))
            d.ellipse(P([(40, 18), (120, 34)]), fill=(190, 54, 66, 255))
            d.polygon(P([(135, 26), (146, 26), (148, 78), (141, 86), (136, 70)]), fill=(130, 20, 34, 255))
            d.polygon(P([(18, 26), (26, 26), (24, 64), (19, 68)]), fill=(130, 20, 34, 255))
            d.line(P([(40, 40), (46, 94)]), fill=(255, 255, 255, 80), width=int(4 * ss))
        return sprite(160, 220, draw, scale)
    return cached(("goblet", scale), make)


def bread(scale):
    def make():
        def draw(d, P, ss):
            d.ellipse(P([(10, 20), (290, 150)]), fill=(138, 88, 44, 255))
            d.ellipse(P([(20, 20), (280, 130)]), fill=(184, 124, 62, 255))
            d.ellipse(P([(60, 26), (240, 80)]), fill=(214, 156, 86, 255))
            for x in (80, 120, 160, 200):
                d.line(P([(x, 40), (x + 30, 100)]), fill=(240, 205, 140, 255), width=int(7 * ss))
        return sprite(300, 160, draw, scale)
    return cached(("bread", scale), make)


def road(hy, A, ph0, w1, pw=1.5, k=1.2):
    d = np.clip((YY - hy) / (H - hy), 0, 1)
    cx = W * 0.5 + A * W * (d ** 0.6) * np.sin(TAU * k * d + ph0)
    hw = 1.5 + w1 * W * d ** pw
    m = np.clip((hw - np.abs(XX - cx)) / 1.5 + .5, 0, 1) * (YY > hy)
    return m.astype(np.float32), cx, d


def road_x(y, hy, A, ph0, k=1.2):
    d = min(max((y - hy) / (H - hy), 0), 1)
    return W * 0.5 + A * W * (d ** 0.6) * math.sin(TAU * k * d + ph0)


# ================================================================== ESCENAS
def skyline(base, hmax, seed):
    r = np.random.default_rng(seed)
    prof = np.zeros(W, np.float32)
    blocks, x = [], 0
    while x < W:
        bw = int(r.uniform(14, 42))
        roof = base * H - r.uniform(.25, 1.0) * hmax * H
        prof[x:x + bw] = roof
        blocks.append((x, min(bw, W - x), roof))
        x += bw
    return prof, blocks


def s01(f):  # ciudad en penumbra azul, vista desde una ventana
    ph = f / N
    img = vgrad([(0, (8, 14, 38)), (0.28, (22, 40, 84)), (0.48, (70, 96, 144)),
                 (0.60, (160, 156, 182)), (0.66, (205, 178, 172)), (1, (40, 44, 70))])
    c = smoothstep(.5, .8, field(ph, 51, (1.2, 3), (4, 9)))
    img = blend(img, C(130, 150, 200), c * 0.30 * (1 - smoothstep(.40, .62, V)))
    specs = [(0.655, 0.05, C(70, 78, 112), C(46, 54, 86), 1, False),
             (0.70, 0.08, C(40, 46, 76), C(26, 30, 54), 2, True),
             (0.77, 0.11, C(16, 20, 38), C(8, 10, 22), 3, True)]
    for base, hmax, top, bot, seed, wins in specs:
        prof, blocks = skyline(base, hmax, seed)
        img = fill_ridge(img, prof, top, bot, depth=.35)
        if wins:
            r = np.random.default_rng(seed * 11)
            im = Image.new("L", (W, H), 0)
            d = ImageDraw.Draw(im)
            for x, bw, roof in blocks:
                for wx in range(x + 3, x + bw - 3, 6):
                    for wy in range(int(roof) + 5, int(roof) + 140, 8):
                        if r.random() < 0.17:
                            m, p = int(r.integers(1, 3)), r.uniform(0, TAU)
                            v = 0.7 + 0.3 * math.sin(TAU * m * ph + p)
                            d.rectangle([wx, wy, wx + 2, wy + 3], fill=int(255 * v))
            img += C(255, 200, 120) * a3(np.asarray(im, np.float32) / 255.0) * 0.8

    fx0, fx1, fy0, fy1 = .13 * W, .87 * W, .17 * H, .80 * H
    cxm, cym = (fx0 + fx1) / 2, fy0 + .47 * (fy1 - fy0)
    glass = rect_mask(fx0, fx1, fy0, fy1) * (1 - rect_mask(cxm - 3.5, cxm + 3.5, fy0, fy1)) \
        * (1 - rect_mask(fx0, fx1, cym - 3.5, cym + 3.5))
    img += 0.05 * a3(smoothstep(0, 1, (U - V * 0.6 + 0.2)) * glass)
    dw = np.hypot(np.maximum(np.maximum(fx0 - XX, XX - fx1), 0), np.maximum(np.maximum(fy0 - YY, YY - fy1), 0))
    wall = np.zeros((H, W, 3), np.float32) + C(8, 10, 17) + a3(np.exp(-dw / 55)) * F(.16, .20, .32) * 0.5
    sill = rect_mask(fx0 - 14, fx1 + 14, fy1, fy1 + 16)
    wall = blend(wall, C(32, 38, 58), sill)
    wall += F(.3, .36, .5) * a3(np.exp(-((YY - fy1) / 1.5) ** 2) * (XX > fx0 - 14) * (XX < fx1 + 14)) * 0.35
    out = wall * (1 - a3(glass)) + img * a3(glass)
    return vignette(out * (1 + 0.012 * math.sin(TAU * ph)), 1.0)


def s02(f):  # el pastor al amanecer
    ph = f / N
    img = vgrad([(0, (36, 48, 96)), (0.20, (110, 104, 150)), (0.38, (232, 156, 132)),
                 (0.50, (255, 212, 150)), (0.52, (120, 110, 110)), (1, (36, 46, 40))])
    d = np.hypot(XX - W * .64, YY - H * .50)
    img += C(255, 205, 140) * a3(np.exp(-(d / 230) ** 2) * .65 * (1 + .04 * math.sin(TAU * ph)))
    img = blend(img, C(255, 244, 210) * 1.8, 1 - smoothstep(30, 36, d))
    c = smoothstep(.5, .8, field(ph, 61, (1.2, 3), (6, 11)))
    img = blend(img, C(255, 170, 150), c * 0.35 * smoothstep(.1, .3, V) * (1 - smoothstep(.40, .5, V)))
    img += C(255, 220, 160) * a3(god_rays(ph, W * .64, H * .5, 16, 5, 1.4) * (V < .5)) * 0.14
    img = fill_ridge(img, ridge(.515, 9, 5, 4, .9), C(190, 140, 140), C(140, 110, 125), .2)
    img = mist(img, ph, 62, .50, .60, C(255, 200, 170), .35)
    img = fill_ridge(img, ridge(.575, 15, 6, 4, .8), C(120, 100, 112), C(80, 84, 92), .25)
    p3 = ridge(.66, 20, 7, 4, .7)
    img = fill_ridge(img, p3, C(78, 90, 66), C(34, 48, 38), .25)
    k = (.42, .36, .38)
    for i, (xf, off, sc, fl) in enumerate([(.52, 8, .17, 0), (.60, 14, .15, 1), (.70, 6, .13, 0),
                                            (.80, 18, .16, 1), (.88, 10, .12, 0), (.46, 24, .19, 1)]):
        s = sheep_stand(k, sc, i)
        if fl:
            s = s.transpose(Image.FLIP_LEFT_RIGHT)
        xi = int(xf * W)
        img = blend_sprite(img, s, xi, p3[xi] + off + math.sin(TAU * ph + i), .5, .95)
    xi = int(.30 * W)
    img = blend_sprite(img, shepherd((22, 20, 26), .5), xi, p3[xi] + 4, .5, .98)
    p4 = ridge(.84, 8, 8, 3, .8)
    img = fill_ridge(img, p4, C(22, 32, 26), C(10, 16, 12), .2)
    top, arr = blades(ph, 21, 300, .86 * H, H, 14, 52, F(.07, .10, .08), F(.2, .26, .16), sway=7)
    img = over(img, top, arr)
    img += motes(ph, 5, 26, (0, W), (H * .45, H * .8), F(1, .8, .5), .6, amp=16)
    return vignette(img)


def s03(f):  # el Señor es mi pastor: pastor entre ovejas bajo rayos de sol
    ph = f / N
    img = vgrad([(0, (88, 112, 150)), (0.25, (196, 180, 156)), (0.45, (255, 216, 152)),
                 (0.52, (255, 236, 190)), (0.53, (130, 140, 80)), (0.75, (76, 100, 54)), (1, (30, 48, 30))])
    c = smoothstep(.5, .8, field(ph, 71, (1.2, 3), (5, 9)))
    img = blend(img, C(255, 235, 200), c * .35 * (1 - smoothstep(.28, .5, V)))
    sx, sy = W * .68, H * .26
    d = np.hypot(XX - sx, YY - sy)
    img += C(255, 230, 170) * a3(np.exp(-(d / 200) ** 2) * .55 * (1 + .04 * math.sin(TAU * ph)))
    img = blend(img, C(255, 250, 225) * 1.8, 1 - smoothstep(28, 34, d))
    img = fill_ridge(img, ridge(.515, 8, 3, 4, .9), C(170, 175, 120), C(120, 140, 86), .2)
    ray = god_rays(ph, sx, sy, 14, 4, 1.0)
    img += C(255, 228, 160) * a3(ray) * .30
    img = mist(img, ph, 72, .52, .60, C(255, 230, 180), .25)
    for i, (xf, yf, sc, fl) in enumerate([(.18, .60, .16, 1), (.82, .62, .17, 0), (.30, .70, .20, 0),
                                           (.72, .72, .21, 1), (.14, .80, .26, 0), (.88, .83, .27, 1)]):
        s = sheep_stand((1.0, 1.0, .96), sc, i)
        if fl:
            s = s.transpose(Image.FLIP_LEFT_RIGHT)
        img = blend_sprite(img, s, xf * W, yf * H + math.sin(TAU * ph + i * 1.3), .5, .95)
    bob = 2.0 * abs(math.sin(TAU * 2 * ph))
    img = blend_sprite(img, shepherd((34, 28, 30), .6), W * .47, H * .735 - bob, .5, .98)
    top, arr = blades(ph, 22, 320, .88 * H, H, 16, 60, F(.16, .24, .10), F(.42, .5, .2), sway=8)
    img = over(img, top, arr)
    img += motes(ph, 6, 34, (0, W), (H * .25, H * .85), F(1, .88, .55), .7, amp=18, sz=(1.4, 3.4))
    return vignette(img, .6)


def s04(f):  # aguas de reposo
    ph = f / N
    hy = .48 * H
    img = vgrad([(0, (130, 150, 190)), (0.20, (230, 180, 180)), (0.40, (255, 200, 150)),
                 (0.48, (255, 228, 178)), (0.481, (196, 208, 92)), (1, (52, 132, 52))])
    c = smoothstep(.5, .8, field(ph, 81, (1.2, 3), (5, 9)))
    img = blend(img, C(255, 190, 170), c * .4 * (1 - smoothstep(.30, .46, V)))
    img = fill_ridge(img, ridge(.465, 9, 9, 4, .9), C(176, 166, 150), C(140, 150, 120), .2)
    n = field(ph, 83, (4, 10), (14, 30))
    meadow = (V > hy / H)
    img = img * a3(1 - meadow * .12 * (n - .5))
    wm, cx, d = road(hy, .20, .5, .42, 1.6, 1.3)
    refl_sky = C(205, 214, 222) * a3(1 - d ** 0.6) + C(92, 150, 182) * a3(d ** 0.6)
    rip = 0.5 + 0.5 * np.sin(TAU * (46 * np.sqrt(d) - 2 * ph + U * 3))
    water = refl_sky * a3(0.95 + 0.05 * rip)
    g = np.sin(TAU * (U * 60 + 3 * ph)) * np.sin(TAU * (V * 90 - 2 * ph))
    water += F(1, .95, .8) * a3(smoothstep(.85, 1, g) * (1 - d * .6)) * .3
    bank = np.exp(-((np.abs(XX - cx) - (1.5 + .42 * W * d ** 1.6)) / 3.0) ** 2) * (YY > hy)
    img = blend(img, C(40, 76, 42), bank * .45)
    img = blend(img, water, wm)
    img += mist(np.zeros_like(img), ph, 84, .47, .53, C(255, 225, 180), .3)
    top, arr = blades(ph, 23, 420, .8 * H, H, 14, 64, F(.12, .22, .10), F(.4, .55, .24), sway=8)
    img = over(img, top, arr, mult=(1 - wm * .95))
    img += motes(ph, 7, 20, (0, W), (H * .3, H * .75), F(1, .9, .65), .5, amp=14)
    return vignette(img, .7)


def s05(f):  # una oveja descansando
    ph = f / N
    img = vgrad([(0, (232, 190, 146)), (0.30, (255, 220, 168)), (0.50, (250, 214, 150)),
                 (0.56, (170, 170, 96)), (0.75, (96, 122, 62)), (1, (40, 62, 34))])
    img = fill_ridge(img, ridge(.50, 14, 41, 3, .9), C(190, 180, 110), C(130, 150, 84), .2, aa=14)
    img = fill_ridge(img, ridge(.56, 18, 42, 3, .7), C(130, 150, 80), C(90, 120, 60), .2, aa=10)
    im = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(im)
    r = np.random.default_rng(9)
    for i in range(16):
        x = r.uniform(0, W) + 16 * math.sin(TAU * ph + i)
        y = r.uniform(.08, .62) * H + 12 * math.sin(TAU * ph * (1 + i % 2) + i * 2)
        rr = r.uniform(12, 32)
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=int(r.uniform(50, 120)))
    im = im.filter(ImageFilter.GaussianBlur(7))
    img += F(1, .9, .65) * a3(np.asarray(im, np.float32) / 255.0) * .35
    d2 = np.hypot((XX - W * .5), (YY - H * .56) * 1.4)
    img += F(1, .85, .55) * a3(np.exp(-(d2 / 330) ** 2)) * .22
    sh = np.exp(-(((XX - W * .5) / 190) ** 2 + ((YY - H * .69) / 14) ** 2))
    img = blend(img, C(14, 24, 10), sh * .55)
    spr = sheep_lying(.98)
    br = 1 + .014 * math.sin(TAU * ph)
    spr = spr.resize((spr.width, int(spr.height * br)), Image.BICUBIC)
    img = blend_sprite(img, spr, W * .5, H * .70, .5, 1.0)
    img += F(1, .88, .6) * a3(np.exp(-(((XX - W * .42) / 120) ** 2 + ((YY - H * .50) / 60) ** 2))) * .10
    top, arr = blades(ph, 24, 240, .73 * H, H, 20, 76, F(.14, .24, .10), F(.46, .56, .22), sway=7, wmax=3)
    img = over(img, top, arr)
    return vignette(img, .7)


def s06(f):  # sendas de justicia: camino hacia el amanecer
    ph = f / N
    hy = .50 * H
    img = vgrad([(0, (60, 86, 140)), (0.20, (190, 150, 150)), (0.38, (255, 196, 140)),
                 (0.50, (255, 232, 176)), (0.501, (140, 150, 84)), (1, (44, 70, 40))])
    d = np.hypot(XX - W * .5, YY - hy + 6)
    pulse = 1 + .05 * math.sin(TAU * ph)
    img += C(255, 215, 150) * a3(np.exp(-(d / 260) ** 2) * .7 * pulse)
    img += C(255, 235, 190) * a3(np.exp(-(d / 70) ** 2) * .5)
    c = smoothstep(.5, .8, field(ph, 91, (1.2, 3), (5, 9)))
    img = blend(img, C(255, 190, 160), c * .35 * (1 - smoothstep(.3, .48, V)) * smoothstep(.08, .25, V))
    img += C(255, 225, 160) * a3(god_rays(ph, W * .5, hy, 18, 5, 1.3) * (V < .5)) * .18
    img = fill_ridge(img, ridge(.49, 10, 11, 4, .9), C(200, 165, 140), C(160, 140, 120), .2)
    img = fill_ridge(img, ridge(.515, 14, 12, 4, .7), C(130, 130, 90), C(96, 110, 70), .15)
    wm, cx, dd = road(hy + 4, .22, .3, .30, 1.5, 1.0)
    n = field(ph * 0, 93, (6, 14), (20, 40))
    grass = C(150, 160, 90) * a3(1 - dd ** .8) + C(48, 76, 44) * a3(dd ** .8)
    g_mask = (YY > hy + 4).astype(np.float32)
    img = blend(img, grass * a3(.85 + .3 * n), g_mask)
    pcol = C(255, 214, 150) * a3(1 - dd ** .5) + C(176, 134, 92) * a3(dd ** .5)
    pcol = pcol * a3(.96 + .08 * field(0, 94, (8, 16), (30, 60)))
    edge = np.exp(-((np.abs(XX - cx) - (1.5 + .30 * W * dd ** 1.5)) / 3) ** 2) * (YY > hy)
    img = blend(img, C(70, 56, 36), edge * .4)
    img = blend(img, pcol * a3(1 + .35 * np.exp(-dd * 5)), wm)
    img = mist(img, ph, 95, .46, .56, C(255, 226, 180), .4)
    top, arr = blades(ph, 25, 380, .78 * H, H, 14, 60, F(.12, .2, .08), F(.4, .5, .2), sway=8)
    img = over(img, top, arr, mult=(1 - wm * .9))
    img += motes(ph, 8, 26, (0, W), (H * .4, H * .85), F(1, .9, .6), .6, amp=14)
    return vignette(img, .7)


def s07(f):  # valle de sombra, con una luz al fondo
    ph = f / N
    img = vgrad([(0, (5, 8, 20)), (0.4, (14, 22, 44)), (0.55, (40, 52, 80)), (1, (6, 8, 16))])
    r = np.random.default_rng(3)
    stars = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(stars)
    for i in range(60):
        x, y = r.uniform(0, W), r.uniform(0, .45 * H)
        v = int(255 * (.35 + .65 * (.5 + .5 * math.sin(TAU * int(r.integers(1, 3)) * ph + i))))
        sd.point((x, y), fill=v)
    img += F(.8, .85, 1) * a3(np.asarray(stars, np.float32) / 255.0) * .6
    gx, gy = W * .5, H * .52
    pulse = 1 + .07 * math.sin(TAU * ph)
    d = np.hypot(XX - gx, (YY - gy) * 1.3)
    glow = np.exp(-(d / 210) ** 2) * pulse
    img += C(255, 200, 120) * a3(glow) * .75
    img += C(255, 235, 190) * a3(np.exp(-(d / 36) ** 2)) * pulse * .8
    fall = np.exp(-(d / 420) ** 2)
    layers = [(.50, 14, 71, C(110, 120, 150), C(60, 72, 104)), (.56, 22, 72, C(66, 76, 108), C(36, 44, 70)),
              (.64, 30, 73, C(36, 44, 70), C(18, 22, 40))]
    for i, (b, a, s, top, bot) in enumerate(layers):
        p = ridge(b, a, s, 5, 1.0)
        lit = a3(0.4 + 1.0 * fall)
        img = fill_ridge(img, p, top, bot, .3)
        img = mist(img, ph, 75 + i, b + .01, b + .09, C(120, 140, 190) * (0.8 + 0.5 * fall.mean()), .30)
    wm, cx, dd = road(.62 * H, .04, .8, .18, 1.9, .6)
    img = blend(img, C(120, 96, 66) * a3(.3 + 1.2 * np.exp(-dd * 2.5)), wm * .8)
    jl = .012 * np.sin(TAU * 7.3 * V + 1) + .008 * np.sin(TAU * 17 * V + 2)
    jr = .012 * np.sin(TAU * 6.1 * V + 3) + .008 * np.sin(TAU * 15 * V + 1)
    xl = W * (.04 + .27 * np.exp(-((V - .52) / .30) ** 2) + jl)
    xr = W * (.96 - .27 * np.exp(-((V - .52) / .30) ** 2) - jr)
    ml = np.clip((xl - XX) / 1.5 + .5, 0, 1)
    mr = np.clip((XX - xr) / 1.5 + .5, 0, 1)
    rim = (np.exp(-((XX - xl) / 5) ** 2) + np.exp(-((XX - xr) / 5) ** 2)) * np.exp(-(((YY - gy) / (H * .35)) ** 2))
    img = blend(img, C(5, 7, 13), np.maximum(ml, mr))
    img += C(255, 200, 120) * a3(rim * .12)
    img = mist(img, ph, 78, .72, .84, C(80, 100, 150), .25)
    img += motes(ph, 9, 20, (W * .3, W * .7), (H * .35, H * .62), F(1, .85, .5), .9, amp=10, blur=1.4)
    return vignette(img, .5)


def s08(f):  # no los cruzarás solo: dos siluetas caminando
    ph = f / N
    hy = .54 * H
    img = vgrad([(0, (70, 60, 110)), (0.25, (150, 100, 140)), (0.45, (255, 170, 110)),
                 (0.54, (255, 216, 142)), (0.541, (120, 96, 90)), (1, (34, 40, 40))])
    sx, sy = W * .58, hy - 4
    d = np.hypot(XX - sx, YY - sy)
    img += C(255, 200, 130) * a3(np.exp(-(d / 250) ** 2) * .7 * (1 + .04 * math.sin(TAU * ph)))
    img = blend(img, C(255, 240, 200) * 1.8, 1 - smoothstep(34, 40, d))
    c = smoothstep(.5, .8, field(ph, 101, (1.2, 3), (5, 9)))
    img = blend(img, C(255, 150, 140), c * .45 * smoothstep(.08, .25, V) * (1 - smoothstep(.40, .52, V)))
    img = fill_ridge(img, ridge(.53, 10, 14, 4, .8), C(170, 110, 120), C(120, 90, 100), .2)
    img = fill_ridge(img, ridge(.56, 14, 15, 4, .6), C(110, 80, 90), C(70, 64, 72), .2)
    wm, cx, dd = road(hy + 6, .18, .2, .34, 1.5, 1.0)
    g = C(96, 84, 70) * a3(1 - dd ** .8) + C(26, 34, 30) * a3(dd ** .8)
    img = blend(img, g, (YY > hy + 6).astype(np.float32))
    pc = C(220, 160, 110) * a3(1 - dd ** .5) + C(120, 90, 74) * a3(dd ** .5)
    img = blend(img, pc, wm * .95)
    img = mist(img, ph, 105, .50, .58, C(255, 190, 150), .3)
    fy = .83 * H
    fxx = road_x(fy, hy + 6, .18, .2, 1.0)
    bob = 2.2 * abs(math.sin(TAU * 2 * ph))
    sw = 1.2 * math.sin(TAU * ph)
    img = blend_sprite(img, couple((20, 16, 24), .55), fxx + sw, fy - bob, .5, .98)
    top, arr = blades(ph, 26, 300, .86 * H, H, 14, 56, F(.06, .08, .07), F(.2, .2, .15), sway=7)
    img = over(img, top, arr, mult=(1 - wm * .9))
    img += motes(ph, 10, 24, (0, W), (H * .4, H * .85), F(1, .8, .5), .55, amp=14)
    return vignette(img, .8)


def s09(f):  # tu vara y tu cayado me infundirán aliento
    ph = f / N
    img = vgrad([(0, (90, 84, 130)), (0.25, (190, 130, 140)), (0.45, (255, 175, 120)),
                 (0.58, (255, 215, 150)), (0.581, (120, 100, 90)), (1, (34, 42, 34))])
    sx, sy = W * .78, H * .50
    d = np.hypot(XX - sx, YY - sy)
    img += C(255, 205, 140) * a3(np.exp(-(d / 270) ** 2) * .75 * (1 + .04 * math.sin(TAU * ph)))
    img = blend(img, C(255, 240, 205) * 1.8, 1 - smoothstep(38, 44, d))
    c = smoothstep(.5, .8, field(ph, 111, (1.2, 3), (5, 9)))
    img = blend(img, C(255, 160, 140), c * .45 * smoothstep(.06, .24, V) * (1 - smoothstep(.40, .56, V)))
    img += C(255, 215, 150) * a3(god_rays(ph, sx, sy, 14, 4, 1.0)) * .22
    p = ridge(.60, 12, 16, 4, .8)
    img = fill_ridge(img, p, C(120, 94, 100), C(70, 64, 76), .25)
    img = mist(img, ph, 112, .56, .66, C(255, 190, 150), .3)
    p2 = ridge(.68, 14, 17, 4, .6)
    img = fill_ridge(img, p2, C(70, 80, 60), C(30, 40, 30), .3)
    for i, (xf, sc, fl) in enumerate([(.52, .11, 0), (.62, .09, 1), (.74, .10, 0), (.86, .085, 1)]):
        s = sheep_stand((.30, .26, .30), sc, i)
        if fl:
            s = s.transpose(Image.FLIP_LEFT_RIGHT)
        xi = int(xf * W)
        img = blend_sprite(img, s, xi, p2[xi] + 4, .5, .95)
    img = blend(img, C(50, 66, 40) * a3(.6 + .4 * field(0, 113, (6, 14), (20, 50))),
                smoothstep(.70, .76, V))
    st = staff(.70)
    img = blend_sprite(img, st, W * .30, .87 * H, .35, .98)
    top, arr = blades(ph, 27, 340, .84 * H, H, 18, 70, F(.10, .16, .07), F(.34, .44, .16), sway=7)
    img = over(img, top, arr)
    img += motes(ph, 11, 40, (0, W), (H * .2, H * .8), F(1, .85, .5), .8, amp=18, sz=(1.4, 3.8), blur=1.6)
    return vignette(img, .7)


def draw_flame(img, fx, fy, ph, hf0=46, w0=11):
    hf = hf0 * (1 + .05 * math.sin(TAU * ph * 3 + .5) + .03 * math.sin(TAU * ph * 8))
    t = (fy - YY) / hf
    tt = np.clip(t, 0, 1)
    sway = 2.4 * math.sin(TAU * ph * 2) + 1.4 * math.sin(TAU * ph * 5 + 1)
    cxf = fx + sway * tt ** 2
    hw = w0 * np.sin(np.pi * tt ** .62) * (1 - .12 * tt) + .2
    dxn = np.abs(XX - cxf) / hw
    ins = ((t >= 0) & (t <= 1)).astype(np.float32)
    fa = np.exp(-(dxn ** 2) * 1.6) * ins
    core = np.exp(-(dxn ** 2) * 2.8) * (1 - .65 * tt)
    fcol = C(255, 125, 20) * a3(1 - core) + C(255, 246, 210) * a3(core)
    img = img * (1 - a3(fa)) + fcol * a3(fa)
    return blend(img, C(80, 120, 255), np.exp(-((t - .05) / .08) ** 2) * np.exp(-dxn ** 2 * 1.2) * ins * .35)


def s10(f):  # aderezas mesa delante de mí; mi copa está rebosando
    ph = f / N
    flick = 1 + .05 * math.sin(TAU * ph * 3) + .035 * math.sin(TAU * ph * 7 + 1.3) + .02 * math.sin(TAU * ph * 11)
    ty = .66 * H
    img = vgrad([(0, (36, 24, 18)), (0.5, (28, 18, 13)), (0.66, (20, 13, 10)), (1, (20, 13, 10))])
    wx0, wx1, wy0, wy1 = .07 * W, .58 * W, .09 * H, .46 * H
    win = vgrad([(0, (120, 96, 120)), (0.15, (255, 170, 120)), (0.3, (255, 200, 140)), (1, (255, 190, 120))])
    cl = smoothstep(.5, .8, field(ph, 121, (1.2, 3), (5, 9)))
    win = blend(win, C(255, 150, 120), cl * .35)
    cxm, cym = (wx0 + wx1) / 2, (wy0 + wy1) / 2
    gm = rect_mask(wx0, wx1, wy0, wy1) * (1 - rect_mask(cxm - 3, cxm + 3, wy0, wy1)) * (1 - rect_mask(wx0, wx1, cym - 3, cym + 3))
    img = img * (1 - a3(gm)) + win * a3(gm)
    dw = np.hypot(np.maximum(np.maximum(wx0 - XX, XX - wx1), 0), np.maximum(np.maximum(wy0 - YY, YY - wy1), 0))
    img += C(255, 170, 100) * a3(np.exp(-dw / 70) * .16 * (1 - gm))
    t = (XX - (wx0 + (YY - wy1) * .62)) / (.50 * W)
    beam = smoothstep(0, .1, t) * (1 - smoothstep(.88, 1, t)) * (YY > wy1) * np.exp(-(YY - wy1) / (H * .45))
    beam *= 1 - .6 * np.exp(-((t - .5) / .03) ** 2)
    img += C(255, 178, 96) * a3(beam) * .20
    tab = YY > ty
    grain = .5 + .5 * np.sin(TAU * (V * 150 + 4 * field(0, 122, (1, 3), (3, 6))))
    dep = np.clip((YY - ty) / (H - ty), 0, 1)
    tcol = (C(120, 80, 44) * a3(1 - dep) + C(50, 30, 18) * a3(dep)) * a3(.93 + .10 * grain)
    fx, fy = .78 * W, ty - 4
    fcl = np.exp(-(np.hypot(XX - fx, (YY - fy + 90) * 1.0) / 250) ** 2) * flick
    tcol = tcol * a3(.6 + 1.4 * fcl + 1.2 * beam)
    img = blend(img, tcol, smoothstep(ty - 1, ty + 1, YY))
    img += F(1, .7, .35) * a3(np.exp(-(np.hypot(XX - fx, YY - (fy - 100)) / 320) ** 2)) * .35 * flick
    img += F(1, .6, .3) * a3(np.exp(-((YY - ty) / 1.5) ** 2) * (.4 + fcl)) * .35
    for (cx_, w_, h_) in [(.27 * W, 100, 12), (.52 * W, 60, 10), (.78 * W, 40, 8)]:
        sh = np.exp(-(((XX - cx_) / w_) ** 2 + ((YY - ty - 6) / h_) ** 2))
        img = blend(img, C(8, 4, 2), sh * .55)
    wp = np.exp(-(((XX - .52 * W + 6) / 70) ** 2 + ((YY - ty - 14) / 6) ** 2))
    img = blend(img, C(110, 12, 26), wp * .75)
    img = blend_sprite(img, bread(.62), .27 * W, ty + 4, .5, .98)
    gb = goblet(.82)
    img = blend_sprite(img, gb, .52 * W, ty + 4, .5, .98)
    cwid = 22
    cb = (np.abs(XX - fx) <= cwid) * (YY >= ty - 150) * (YY <= ty) * np.clip(cwid - np.abs(XX - fx) + .8, 0, 1)
    shade = .55 + .45 * np.cos((XX - fx) / cwid * 1.3)
    img = blend(img, C(238, 222, 188) * a3(shade * (.45 + .6 * flick)), cb)
    img = blend(img, C(255, 225, 160), np.exp(-((((XX - fx) / (cwid * .9)) ** 4) + ((YY - (ty - 150)) / 3.5) ** 2)) * .9)
    img = blend(img, C(20, 14, 10), ((np.abs(XX - fx) < 1.2) * (YY > ty - 162) * (YY < ty - 150)).astype(np.float32))
    img = draw_flame(img, fx, ty - 156, ph, hf0=62, w0=14)
    img += motes(ph, 12, 34, (wx0, wx1 + 40), (wy1 - 20, ty - 20), F(1, .78, .45), .8, amp=12, sz=(1.0, 2.6), blur=1.2)
    return vignette(img, .9)


def s11(f):  # el bien y la misericordia me seguirán: campo dorado
    ph = f / N
    hy = .50 * H
    img = vgrad([(0, (110, 120, 170)), (0.18, (230, 160, 150)), (0.36, (255, 190, 130)),
                 (0.50, (255, 225, 160)), (0.501, (215, 165, 80)), (1, (140, 100, 36))])
    d = np.hypot(XX - W * .5, YY - hy + 4)
    img += C(255, 215, 150) * a3(np.exp(-(d / 260) ** 2) * .7 * (1 + .04 * math.sin(TAU * ph)))
    img = blend(img, C(255, 244, 205) * 1.8, 1 - smoothstep(30, 36, d))
    c = smoothstep(.5, .8, field(ph, 131, (1.2, 3), (5, 9)))
    img = blend(img, C(255, 170, 140), c * .4 * smoothstep(.06, .24, V) * (1 - smoothstep(.38, .5, V)))
    img += C(255, 225, 160) * a3(god_rays(ph, W * .5, hy, 16, 5, 1.3) * (V < .5)) * .15
    img = fill_ridge(img, ridge(.49, 10, 18, 4, .9), C(190, 140, 120), C(150, 120, 100), .2)
    dd = np.clip((YY - hy) / (H - hy), 0, 1)
    wave = np.sin(TAU * (U * 2.2 + V * 7 - ph)) * .5 + np.sin(TAU * (U * 4.4 - V * 5 - 2 * ph)) * .25
    fld = (C(236, 186, 96) * a3(1 - dd ** .7) + C(150, 104, 36) * a3(dd ** .7)) * a3(1 + .13 * wave * (.3 + dd))
    img = blend(img, fld, (YY > hy + 2).astype(np.float32))
    wm, cx, _ = road(hy + 2, .16, .6, .26, 1.6, 1.0)
    img = blend(img, C(200, 150, 90) * a3(1 - dd * .35), wm * .75)
    img = mist(img, ph, 133, .50, .58, C(255, 215, 160), .3)
    t1, a1 = blades(ph, 28, 420, .56 * H, .76 * H, 10, 30, F(.62, .42, .14), F(.95, .78, .42), 4, ears=True, wmax=1.6)
    img = over(img, t1, a1, mult=(1 - wm * .85))
    t2, a2 = blades(ph, 29, 280, .80 * H, H, 40, 120, F(.5, .32, .08), F(.9, .7, .32), 9, ears=True, wmax=2.8, km=1.2)
    img = over(img, t2, a2, mult=(1 - wm * .5))
    img += motes(ph, 13, 34, (0, W), (H * .3, H * .85), F(1, .88, .55), .7, amp=18, sz=(1.2, 3.2), blur=1.4)
    return vignette(img, .7)


def s12(f):  # amanecer sereno sobre el mar
    ph = f / N
    hy = .56 * H
    img = vgrad([(0, (24, 34, 76)), (0.22, (70, 82, 134)), (0.42, (214, 142, 128)), (0.54, (255, 208, 150)),
                 (0.5601, (240, 176, 136)), (0.72, (120, 112, 150)), (1, (22, 32, 66))])
    sky = 1 - smoothstep(.555, .56, V)
    c = smoothstep(.5, .78, field(ph, 141, (1.2, 3.2), (5, 10)))
    img = blend(img, C(255, 176, 150), c * sky * smoothstep(.1, .28, V) * (1 - smoothstep(.44, .55, V)) * .5)
    d = np.hypot(XX - W / 2, YY - hy)
    pulse = 1 + .05 * math.sin(TAU * ph)
    img += C(255, 200, 130) * a3(np.exp(-(d / 280) ** 2) * .65 * pulse * sky)
    img += C(255, 180, 120) * a3(np.exp(-(d / 600) ** 2) * .18 * sky)
    img = blend(img, C(255, 246, 214) * 1.8, (1 - smoothstep(44, 50, d)) * sky)
    img += C(255, 220, 160) * a3(god_rays(ph, W / 2, hy, 18, 5, 1.5) * (V < hy / H)) * .14
    w = np.clip(V - hy / H, 0, None)
    wm = (V > hy / H).astype(np.float32)
    swell = 1 + .05 * np.sin(TAU * (V * 9 - ph)) * np.clip(w * 3, 0, 1) + .03 * np.sin(TAU * (U * 3 + V * 30 + 2 * ph))
    img = img * a3(swell * wm + (1 - wm))
    width = .035 + .32 * w
    band = .5 + .5 * np.sin(TAU * (55 * np.sqrt(w) - 2 * ph))
    band2 = .5 + .5 * np.sin(TAU * (U * 22 + 3 * ph) + 4 * w)
    col = np.exp(-((U - .5) / width) ** 2) * wm * np.clip(1 - w * 1.3, 0, 1)
    img += C(255, 212, 145) * a3(col * (.4 + .6 * band) * (.55 + .45 * band2)) * .65
    g = np.sin(TAU * (U * 42 + 2 * ph)) * np.sin(TAU * (V * 120 - 3 * ph))
    img += F(1, .95, .8) * a3(smoothstep(.8, 1, g) * np.exp(-((U - .5) / (width * 2.2)) ** 2) * wm * np.clip(1 - w * 1.2, 0, 1)) * .28
    img += F(1, .8, .6) * a3(np.exp(-((YY - hy) / 2.5) ** 2)) * .25
    img += motes(ph, 14, 12, (0, W), (H * .1, H * .5), F(1, .85, .6), .3, amp=10)
    return vignette(img, .8)


SCENES = [
    ("01_ciudad_penumbra_azul.gif", s01), ("02_pastor_amanecer.gif", s02),
    ("03_pastor_ovejas_luz.gif", s03), ("04_agua_reposo_pradera.gif", s04),
    ("05_oveja_descansando.gif", s05), ("06_sendero_amanecer.gif", s06),
    ("07_valle_sombra_luz.gif", s07), ("08_dos_siluetas_camino.gif", s08),
    ("09_cayado_luz_cielo.gif", s09), ("10_mesa_luz_calida.gif", s10),
    ("11_campo_dorado_atardecer.gif", s11), ("12_amanecer_horizonte_calma.gif", s12),
]


# ============================================================== exportación
def to_pil(arr):
    a = (np.clip(arr, 0, 1) * 255 + .5).astype(np.uint8)
    return Image.fromarray(a).resize((OUT_W, OUT_H), Image.LANCZOS)


def save_gif(path, frames, dither=0):
    idx = [0, len(frames) // 5, 2 * len(frames) // 5, 3 * len(frames) // 5, 4 * len(frames) // 5]
    sheet = Image.new("RGB", (216 * 5, 384))
    for i, k in enumerate(idx):
        sheet.paste(frames[k].resize((216, 384)), (216 * i, 0))
    pal = sheet.quantize(256)
    q = [fr.quantize(palette=pal, dither=dither) for fr in frames]
    q[0].save(path, save_all=True, append_images=q[1:], duration=FRAME_MS,
              loop=0, optimize=False, disposal=1)


def main():
    global N
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join("assets", "religioso", "images"))
    ap.add_argument("--frames", type=int, default=N)
    ap.add_argument("--only", default="", help="p. ej. 1,2,3")
    ap.add_argument("--png", action="store_true", help="solo un fotograma PNG por escena")
    args = ap.parse_args()
    N = args.frames
    sel = {int(x) for x in args.only.split(",") if x.strip()}
    os.makedirs(args.out, exist_ok=True)
    for idx, (name, fn) in enumerate(SCENES, 1):
        if sel and idx not in sel:
            continue
        if args.png:
            to_pil(fn(N // 3)).save(os.path.join(args.out, name.replace(".gif", ".png")))
            print("PNG", name)
            continue
        frames = [to_pil(fn(f)) for f in range(N)]
        path = os.path.join(args.out, name)
        save_gif(path, frames, DITHER if idx in DITHER_SCENES else 0)
        print(f"{path}  {os.path.getsize(path) / 1e6:.1f} MB", flush=True)


if __name__ == "__main__":
    main()
