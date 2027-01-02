"""Lip sync against the voice (VISION.md, voices and dialogue: "lip sync that looks natural"): does the mouth move
with the sound? Report only: it measures, it never changes a key.

From a take's loudness (its WAV, in 10 ms windows) and the face's jaw as it evaluates, frame by frame, it names

- a mouth shut while the voice is loud for longer than about a quarter of a second ("mouth shut on a loud sound,
  frames 40–47"): a word the lips never open for, or a take that is out of sync;
- a mouth hanging open in silence for as long ("mouth open in silence, frames 80–92"): a line that ends before the
  mouth does, or keys that lag the audio.

An M, B or P closes the lips for a frame or two on a loud word, and a mouth relaxes shut over a few frames once a
word ends: both are shorter than the limit, so a natural lip sync is clean. Loud and silent are relative to the take
(its loud 95th percentile and its noise floor), so a quiet recording is judged as fairly as a hot one.

    voice = wav_loudness(open("take.wav", "rb").read())     # {"hop": 0.01, "db": [...]}
    db = per_frame(voice, fps=24, frames=n)                  # the loudest window in each frame
    issues = check(db, jaw, fps=24, first=start_frame)

With no audio (a motion test speaks a fixed line), ``from_words`` stands in a voice from the words' timings.
"""
from __future__ import annotations

import io
import wave

import numpy as np

DEFAULTS = {
    "hop_s": 0.01,            # loudness windows
    "min_s": 0.25,            # a mismatch shorter than this isn't named (a closure on an M, a mouth relaxing)
    "loud_db": 15.0,          # within this many dB of the take's loud level (its 95th percentile) is loud ...
    "quiet_db": 6.0,          # ... and within this of its noise floor (10th percentile) is silence
    "contrast_db": 15.0,      # a take with less range than this between floor and loud can't be judged
    "shut": 0.05,             # jawOpen at or under this is a shut mouth (an M/B/P closes to 0.03) ...
    "open": 0.15,             # ... and at or over this an open one
}
SILENT_DB = -90.0


def wav_loudness(data: bytes, hop_s: float = DEFAULTS["hop_s"]) -> dict:
    """{"hop": seconds, "db": [dBFS per window]} of a PCM WAV (8, 16, 24 or 32-bit, any channels, mixed to mono)."""
    with wave.open(io.BytesIO(data)) as w:
        rate, width, chans = w.getframerate(), w.getsampwidth(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    if width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(float) - 128) / 128
    elif width == 2:
        x = np.frombuffer(raw, "<i2").astype(float) / 32768
    elif width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(float) / (1 << 23)
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(float) / 2**31
    else:
        raise ValueError(f"unsupported WAV sample width {width}")
    x = x.reshape(-1, chans).mean(axis=1) if chans > 1 else x
    hop = max(1, int(round(rate * hop_s)))
    n = len(x) // hop
    if not n:
        return {"hop": hop / rate, "db": []}
    rms = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1))
    db = 20 * np.log10(np.maximum(rms, 10 ** (SILENT_DB / 20)))
    return {"hop": hop / rate, "db": [round(float(v), 1) for v in db]}


def from_words(words: list[dict], seconds: float | None = None, hop_s: float = DEFAULTS["hop_s"], level: float = -20.0) -> dict:
    """A stand-in voice from the words' timings: ``level`` dB through each word, silence between (for a line with no
    audio, such as a motion test's)."""
    end = max([float(w["end"]) for w in words] + [seconds or 0.0])
    n = int(np.ceil(end / hop_s)) + 1
    db = np.full(n, SILENT_DB)
    for w in words:
        db[int(float(w["start"]) / hop_s):int(np.ceil(float(w["end"]) / hop_s))] = level
    return {"hop": hop_s, "db": [float(v) for v in db], "from": "words"}


def per_frame(voice: dict, fps: float, frames: int, offset: int = 0) -> list[float]:
    """The voice's loudest window within each of ``frames`` frames; frame ``offset`` is the voice's t=0 (frames
    before it, or past its end, are silent)."""
    db = np.asarray(voice.get("db") or [], float)
    hop = float(voice.get("hop") or DEFAULTS["hop_s"])
    out = []
    for f in range(frames):
        a, b = (f - offset) / fps, (f - offset + 1) / fps
        i, j = max(0, int(a / hop)), min(len(db), int(np.ceil(b / hop)))
        out.append(round(float(db[i:j].max()), 1) if j > i and b > 0 else SILENT_DB)
    return out


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    out, start = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def levels(db: list[float], **options) -> dict | None:
    """The take's loud level and noise floor (dB), and the thresholds for loud and silent; None when it has too
    little range to judge (all noise, or one steady tone)."""
    o = {**DEFAULTS, **options}
    x = np.asarray(db, float)
    if not len(x):
        return None
    loud, floor = float(np.percentile(x, 95)), float(np.percentile(x, 10))
    if loud - floor < o["contrast_db"]:
        return None
    return {"loud": round(loud, 1), "floor": round(floor, 1), "loud_at": round(loud - o["loud_db"], 1),
            "quiet_at": round(min(floor + o["quiet_db"], loud - o["loud_db"] - 3), 1)}


def check(db: list[float], jaw: list[float], fps: float, first: int = 1, **options) -> dict:
    """{"issues": [...], "ok", "levels", "frames", "loud_frames"} for a voice (dB per frame) against the jaw
    (jawOpen per frame), both from frame ``first``. Issues: "mouth_shut_loud" and "mouth_open_silent", with the
    frames, how long (s) and plain words, as the motion check lists them."""
    o = {**DEFAULTS, **options}
    n = min(len(db), len(jaw))
    res = {"issues": [], "ok": True, "frames": [first, first + n - 1] if n else [], "levels": None, "loud_frames": 0}
    if n < 2:
        return res
    v, j = np.asarray(db[:n], float), np.asarray(jaw[:n], float)
    lv = levels(v, **options)
    res["levels"] = lv
    if lv is None:
        res["skipped"] = "the take has too little range between its loud words and its silence to judge"
        return res
    loud, quiet = v >= lv["loud_at"], v <= lv["quiet_at"]
    res["loud_frames"] = int(loud.sum())
    need = max(2, int(np.ceil(o["min_s"] * fps)))
    for kind, mask, words in (("mouth_shut_loud", loud & (j <= o["shut"]), "mouth shut on a loud sound"),
                              ("mouth_open_silent", quiet & (j >= o["open"]), "mouth open in silence")):
        for a, b in _runs(mask):
            if b - a + 1 < need:
                continue
            secs = round((b - a + 1) / fps, 2)
            res["issues"].append({"kind": kind, "joint": "mouth", "frame": first + a, "frames": [first + a, first + b],
                                  "value": secs, "unit": "s", "severity": "medium" if secs >= 0.5 else "low",
                                  "text": f"{words}, frames {first + a}–{first + b} ({secs:.2f} s)"})
    res["issues"].sort(key=lambda i: i["frame"])
    res["ok"] = not res["issues"]
    return res


def summary(res: dict) -> str:
    if res.get("skipped"):
        return f"not judged against the voice: {res['skipped']}"
    if not res.get("levels"):
        return "not judged against the voice"
    if not res["issues"]:
        return "the mouth moves with the voice (open on every loud stretch, shut in the silences)"
    return "; ".join(i["text"] for i in res["issues"][:4]) + (f"; and {len(res['issues']) - 4} more" if len(res["issues"]) > 4 else "")
