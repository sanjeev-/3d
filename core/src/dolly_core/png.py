"""Just enough PNG for style checks, with zlib and numpy only: read 8- or 16-bit greyscale, grey+alpha, RGB, RGBA and
palette images (not interlaced: Blender doesn't write those), and write 8-bit RGB. Images are float arrays in 0..1,
shape (h, w, 3); alpha is composited over white, the way the stills are looked at in Dolly."""
from __future__ import annotations

import struct
import zlib

import numpy as np

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class PNGError(ValueError):
    pass


def _chunks(data: bytes):
    if data[:8] != SIGNATURE:
        raise PNGError("Not a PNG file.")
    i = 8
    while i + 8 <= len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        body = data[i + 8:i + 8 + n]
        if len(body) != n:
            raise PNGError("The PNG is cut short.")
        yield kind, body
        i += 12 + n
        if kind == b"IEND":
            return
    raise PNGError("The PNG has no end.")


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = np.abs(p - a), np.abs(p - b), np.abs(p - c)
    return np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c))


def _unfilter(raw: bytes, h: int, stride: int, bpp: int) -> np.ndarray:
    rows = np.frombuffer(raw, dtype=np.uint8)
    if rows.size != h * (stride + 1):
        raise PNGError("The PNG's image data is the wrong size.")
    rows = rows.reshape(h, stride + 1)
    out = np.zeros((h, stride), dtype=np.uint8)
    prev = np.zeros(stride, dtype=np.uint8)
    for y in range(h):
        f, line = rows[y, 0], rows[y, 1:]
        if f == 0:
            cur = line.copy()
        elif f == 1:                                   # Sub: a running sum along each byte of the pixel
            cur = (np.cumsum(line.reshape(-1, bpp).astype(np.int64), axis=0) & 0xFF).astype(np.uint8).reshape(-1)
        elif f == 2:
            cur = line + prev                          # uint8 wraps, as PNG wants
        elif f in (3, 4):                              # sequential in x: a plain byte loop is fastest here
            c, ln, up = bytearray(stride), line.tobytes(), prev.tobytes()
            for x in range(stride):
                a = c[x - bpp] if x >= bpp else 0
                b = up[x]
                if f == 3:
                    c[x] = (ln[x] + ((a + b) >> 1)) & 0xFF
                else:
                    cc = up[x - bpp] if x >= bpp else 0
                    pp = a + b - cc
                    pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - cc)
                    c[x] = (ln[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else cc)) & 0xFF
            cur = np.frombuffer(bytes(c), dtype=np.uint8)
        else:
            raise PNGError(f"Unknown PNG filter {f}.")
        out[y] = cur
        prev = out[y]
    return out


def read(data: bytes) -> np.ndarray:
    """PNG bytes -> float RGB array (h, w, 3) in 0..1."""
    ihdr, idat, palette, trns = None, [], None, None
    for kind, body in _chunks(data):
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"PLTE":
            palette = np.frombuffer(body, dtype=np.uint8).reshape(-1, 3)
        elif kind == b"tRNS":
            trns = np.frombuffer(body, dtype=np.uint8)
    if ihdr is None:
        raise PNGError("The PNG has no header.")
    w, h, depth, ctype, _, _, interlace = ihdr
    if interlace:
        raise PNGError("Interlaced PNGs aren't supported; save it without interlacing.")
    if ctype not in CHANNELS or depth not in ((1, 2, 4, 8) if ctype == 3 else (8, 16)):
        raise PNGError(f"Unsupported PNG (colour type {ctype}, {depth}-bit).")
    ch = CHANNELS[ctype]
    if ctype == 3:
        if palette is None:
            raise PNGError("A palette PNG with no palette.")
        stride = (w * depth + 7) // 8
        px = _unfilter(zlib.decompress(b"".join(idat)), h, stride, 1)
        bits = np.unpackbits(px, axis=1)[:, : w * depth].reshape(h, w, depth) if depth < 8 else px[:, :, None]
        idx = (bits * (1 << np.arange(depth - 1, -1, -1))).sum(axis=2) if depth < 8 else px
        rgb = palette[np.clip(idx, 0, len(palette) - 1)].astype(np.float64) / 255
        if trns is not None:
            alpha = np.ones(256)
            alpha[: len(trns)] = trns / 255
            a = alpha[np.clip(idx, 0, 255)][..., None]
            rgb = rgb * a + (1 - a)
        return rgb
    bpp = ch * depth // 8
    px = _unfilter(zlib.decompress(b"".join(idat)), h, w * bpp, bpp)
    if depth == 16:
        arr = px.reshape(h, w * ch, 2).astype(np.uint32)
        vals = ((arr[..., 0] << 8) | arr[..., 1]).reshape(h, w, ch) / 65535.0
    else:
        vals = px.reshape(h, w, ch) / 255.0
    if ch in (1, 2):
        rgb = np.repeat(vals[..., :1], 3, axis=2)
    else:
        rgb = vals[..., :3]
    if ch in (2, 4):                                  # composite over white
        a = vals[..., -1:]
        rgb = rgb * a + (1 - a)
    return rgb.astype(np.float64)


def write(rgb: np.ndarray, filter_type: int = 0) -> bytes:
    """Float (or uint8) RGB array (h, w, 3) -> 8-bit RGB PNG bytes. ``filter_type`` 0-4 (tests use the others)."""
    a = rgb if rgb.dtype == np.uint8 else (np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8)
    if a.ndim != 3 or a.shape[2] != 3:
        raise PNGError("write() takes an (h, w, 3) image.")
    h, w, _ = a.shape
    rows = a.reshape(h, w * 3).astype(np.int32)
    out = bytearray()
    prev = np.zeros(w * 3, dtype=np.int32)
    for y in range(h):
        line = rows[y]
        left = np.concatenate([np.zeros(3, dtype=np.int32), line[:-3]])
        ul = np.concatenate([np.zeros(3, dtype=np.int32), prev[:-3]])
        pred = {0: 0, 1: left, 2: prev, 3: (left + prev) // 2, 4: _paeth(left, prev, ul)}[filter_type]
        out.append(filter_type)
        out += ((line - pred) & 0xFF).astype(np.uint8).tobytes()
        prev = line

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(out), 6)) + chunk(b"IEND", b""))
