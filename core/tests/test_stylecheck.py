"""Golden-image style checks with synthetic images: the PNG codec and the comparison."""
import struct
import zlib

import numpy as np
import pytest

from dolly_core import png
from dolly_core.stylecheck import compare, compare_images


def cel_still(h=120, w=160, coat=(0.18, 0.2, 0.32), shift=0):
    """A flat 'cel' figure: paper background, a coat block with an ink outline, a skin-tone face."""
    img = np.ones((h, w, 3)) * np.array([0.98, 0.98, 0.976])
    x0 = 50 + shift
    img[40:110, x0:x0 + 60] = coat
    img[38:40, x0:x0 + 60] = img[110:112, x0:x0 + 60] = 0.07
    img[15:40, x0 + 18:x0 + 42] = (0.93, 0.76, 0.62)
    return img


def test_png_round_trip_for_every_filter():
    img = np.random.default_rng(3).random((23, 31, 3))
    for f in range(5):
        back = png.read(png.write(img, f))
        assert back.shape == img.shape and np.abs(back - np.round(img * 255) / 255).max() < 1e-9


def _raw_png(w, h, ctype, depth, rows: bytes, extra=b""):
    def chunk(k, b):
        return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xFFFFFFFF)
    return png.SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0)) + extra + \
        chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def test_png_reads_16_bit_alpha_grey_and_palette():
    # 16-bit RGBA, one pixel: half-transparent black over white -> mid grey
    rgba16 = _raw_png(1, 1, 6, 16, b"\x00" + struct.pack(">HHHH", 0, 0, 0, 32768))
    assert np.allclose(png.read(rgba16), 0.5, atol=0.01)
    grey = _raw_png(2, 1, 0, 8, b"\x00\x00\xff")
    assert np.allclose(png.read(grey)[0, :, 0], [0, 1])
    plte = struct.pack(">I", 6) + b"PLTE" + bytes([255, 0, 0, 0, 0, 255])
    plte += struct.pack(">I", zlib.crc32(b"PLTE" + bytes([255, 0, 0, 0, 0, 255])) & 0xFFFFFFFF)
    pal = _raw_png(2, 1, 3, 8, b"\x00\x00\x01", extra=plte)
    assert np.allclose(png.read(pal)[0], [[1, 0, 0], [0, 0, 1]])
    with pytest.raises(png.PNGError):
        png.read(b"GIF89a")


def test_identical_stills_score_zero():
    m, hm = compare(png.write(cel_still()), png.write(cel_still()))
    assert m["score"] == 0 and m["changed"] == 0 and m["ssim"] == 1 and m["delta_e"] == 0
    assert hm[:8] == png.SIGNATURE


def test_a_colour_change_is_found_where_it_is():
    ref, new = cel_still(), cel_still(coat=(0.45, 0.12, 0.1))        # the coat turns from navy to red
    m = compare_images(ref, new)
    diff = m["diff"]
    assert m["score"] > 0.1 and 0.15 < m["changed"] < 0.4
    assert diff[60:100, 60:100].mean() > 0.9                           # the coat
    assert diff[:10, :10].max() == 0                                   # the background is untouched
    heat = png.read(compare(png.write(ref), png.write(new))[1])
    assert heat[80, 80].mean() < 0.2 and heat[5, 5].mean() > 0.9       # dark where it changed, light where it didn't


def test_more_change_scores_higher():
    ref = cel_still()
    small = compare_images(ref, cel_still(shift=2))["score"]
    big = compare_images(ref, cel_still(shift=20))["score"]
    assert 0 < small < big


def test_different_sizes_are_compared_like_for_like():
    half = cel_still(120, 160)
    full = np.kron(half, np.ones((2, 2, 1)))                           # the same still at twice the resolution
    m = compare_images(full, half)
    assert m["score"] < 0.05 and m["size"] == [320, 240]
    assert compare_images(full, cel_still(120, 160, coat=(0.45, 0.12, 0.1)))["score"] > 0.1
