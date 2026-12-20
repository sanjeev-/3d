"""Golden-image style checks, part 1: compare a new still with an approved reference still of the same view (a
character's turnaround angle, a set's camera) and say how different it looks, and where.

Numbers, not judgements: the score says how much changed (0 = identical, 1 = nothing alike); the filmmaker decides
whether a change is wanted. Two measures, because the cel style can change two ways:

- structure: SSIM on luminance (lines, shapes, shading bands moving), over 7x7 windows;
- colour: CIE76 ΔE in Lab (a flat colour drifting, which SSIM barely sees).

Per pixel, the difference is the larger of the two (structure as 1 - SSIM, colour as ΔE / 25, both clipped to 0..1);
the score is its mean, and ``changed`` is the share of pixels that clearly differ (difference > 0.2). The heat map is
the reference, faded, with differences drawn darker (one ink ramp, light to dark).
"""
from __future__ import annotations

import numpy as np

from . import png

MAX_SIDE = 1024                 # compare at most this many pixels across (renders are compared like for like)
WINDOW = 7
DELTA_E_FULL = 25.0             # ΔE at which a colour counts as fully different
CHANGED = 0.2
INK = np.array([0x12, 0x12, 0x11]) / 255.0
PAPER = np.array([0xFB, 0xFB, 0xF9]) / 255.0


def resize(img: np.ndarray, h: int, w: int) -> np.ndarray:
    """Area-ish resize by bilinear sampling (enough to line two renders of the same view up)."""
    H, W = img.shape[:2]
    if (H, W) == (h, w):
        return img
    ys = (np.arange(h) + 0.5) * H / h - 0.5
    xs = (np.arange(w) + 0.5) * W / w - 0.5
    y0 = np.clip(np.floor(ys).astype(int), 0, H - 1); y1 = np.clip(y0 + 1, 0, H - 1)
    x0 = np.clip(np.floor(xs).astype(int), 0, W - 1); x1 = np.clip(x0 + 1, 0, W - 1)
    wy = np.clip(ys - y0, 0, 1)[:, None, None]; wx = np.clip(xs - x0, 0, 1)[None, :, None]
    top = img[y0][:, x0] * (1 - wx) + img[y0][:, x1] * wx
    bot = img[y1][:, x0] * (1 - wx) + img[y1][:, x1] * wx
    return top * (1 - wy) + bot * wy


def _linear(rgb):
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB (0..1) -> CIE Lab (D65)."""
    lin = _linear(rgb)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def _box(x: np.ndarray, k: int) -> np.ndarray:
    """Mean over k x k windows (same size, edges padded by reflection), via an integral image."""
    p = k // 2
    xp = np.pad(x, p, mode="reflect")
    c = np.cumsum(np.cumsum(xp, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s / (k * k)


def ssim_map(a: np.ndarray, b: np.ndarray, k: int = WINDOW) -> np.ndarray:
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    ma, mb = _box(a, k), _box(b, k)
    va = _box(a * a, k) - ma * ma
    vb = _box(b * b, k) - mb * mb
    cov = _box(a * b, k) - ma * mb
    return ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))


def compare_images(ref: np.ndarray, new: np.ndarray) -> dict:
    """Two float RGB images -> {"score", "ssim", "delta_e", "changed", "size", "diff"} (diff: per-pixel 0..1)."""
    H, W = ref.shape[:2]
    scale = min(1.0, MAX_SIDE / max(H, W))
    h, w = max(WINDOW, round(H * scale)), max(WINDOW, round(W * scale))
    ref, new = resize(ref, h, w), resize(new, h, w)
    luma = lambda x: x @ np.array([0.2126, 0.7152, 0.0722])
    s = ssim_map(luma(ref), luma(new))
    de = np.linalg.norm(lab(ref) - lab(new), axis=-1)
    diff = np.maximum(np.clip(1 - s, 0, 1), np.clip(de / DELTA_E_FULL, 0, 1))
    return {"score": round(float(diff.mean()), 4), "ssim": round(float(s.mean()), 4), "delta_e": round(float(de.mean()), 2),
            "changed": round(float((diff > CHANGED).mean()), 4), "size": [w, h], "diff": diff}


def heat_map(ref: np.ndarray, diff: np.ndarray) -> np.ndarray:
    h, w = diff.shape
    ghost = resize(ref, h, w) @ np.array([0.2126, 0.7152, 0.0722])
    base = PAPER * (0.82 + 0.18 * ghost[..., None])               # the reference, faded towards paper
    d = np.clip(diff * 1.6, 0, 1)[..., None]                      # small differences still show
    return base * (1 - d) + INK * d


def compare(ref_png: bytes, new_png: bytes) -> tuple[dict, bytes]:
    """PNG bytes of the reference and the new still -> (metrics, heat-map PNG bytes)."""
    ref, new = png.read(ref_png), png.read(new_png)
    m = compare_images(ref, new)
    hm = png.write(heat_map(ref, m.pop("diff")))
    return m, hm
