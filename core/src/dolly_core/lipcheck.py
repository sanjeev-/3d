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


def combine(voices: list[dict], fps: float) -> dict | None:
    """Several takes (each a loudness with ``start``, the frame of its t=0) as one voice from the earliest start: the
    loudest of them at each moment. None when there are none."""
    voices = [v for v in voices if v and v.get("db")]
    if not voices:
        return None
    hop = float(voices[0].get("hop") or DEFAULTS["hop_s"])
    s0 = min(int(v.get("start", 1)) for v in voices)
    parts = []
    for v in voices:
        db = np.asarray(v["db"], float)
        h = float(v.get("hop") or hop)
        if abs(h - hop) > 1e-9:                    # resample onto the first take's windows
            db = np.interp(np.arange(int(len(db) * h / hop)) * hop, np.arange(len(db)) * h, db)
        parts.append((int(round((int(v.get("start", 1)) - s0) / fps / hop)), db))
    out = np.full(max(o + len(d) for o, d in parts), SILENT_DB)
    for o, d in parts:
        out[o:o + len(d)] = np.maximum(out[o:o + len(d)], d)
    return {"hop": hop, "db": [round(float(x), 1) for x in out], "start": s0,
            "from": "words" if all(v.get("from") == "words" for v in voices) else "audio"}


def per_frame(voice: dict, fps: float, frames: int, offset: int = 0) -> list[float | None]:
    """The voice's loudest window within each of ``frames`` frames; frame ``offset`` is the voice's t=0. Frames
    before it or past its end are None: nothing is known there (another take, a line not recorded yet), so they
    aren't judged."""
    db = np.asarray(voice.get("db") or [], float)
    hop = float(voice.get("hop") or DEFAULTS["hop_s"])
    out = []
    for f in range(frames):
        a, b = (f - offset) / fps, (f - offset + 1) / fps
        i, j = max(0, int(a / hop)), min(len(db), int(np.ceil(b / hop)))
        out.append(round(float(db[i:j].max()), 1) if j > i and a >= 0 else None)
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
    x = np.asarray([v for v in db if v is not None], float)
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
    known = np.asarray([x is not None for x in db[:n]])
    v = np.asarray([SILENT_DB if x is None else x for x in db[:n]], float)
    j = np.asarray(jaw[:n], float)
    lv = levels(db[:n], **options)
    res["levels"] = lv
    if lv is None:
        res["skipped"] = "the take has too little range between its loud words and its silence to judge"
        return res
    loud, quiet = known & (v >= lv["loud_at"]), known & (v <= lv["quiet_at"])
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


def follow(db: list[float | None], jaw: list[float], fps: float, keep: list[int] = (), first: int = 0,
           **options) -> tuple[list[float], list[dict]]:
    """The jaw made to follow the voice where ``check`` finds it doesn't: on a loud stretch with the mouth shut it
    opens in proportion to the loudness (up to 80% of the take's own widest jaw), and in a silence with the mouth open
    it relaxes shut, each eased in and out over a few frames, never faster than a mouth shape may move in a frame.
    Frames in ``keep`` (the M/B/P closures, as indices) keep their value. Returns (the new jaw, the stretches it
    changed: check's issues, numbered from frame ``first``). Proposes only: the caller keys it as a change to approve."""
    o = {**DEFAULTS, **options}
    j = np.asarray(jaw, float).copy()
    r = check(db, list(j), fps, first=first, **options)
    if not r["issues"] or r["levels"] is None:
        return list(j), []
    lv, n = r["levels"], len(j)
    v = np.asarray([SILENT_DB if x is None else x for x in db[:n]], float)
    widest = max(float(j.max()), o["open"] * 2)
    want = j.copy()
    for i in r["issues"]:
        a, b = (f - first for f in i["frames"])
        if i["kind"] == "mouth_shut_loud":
            level = np.clip((v[a:b + 1] - lv["quiet_at"]) / max(lv["loud"] - lv["quiet_at"], 1e-6), 0, 1)
            want[a:b + 1] = np.maximum(j[a:b + 1], 0.8 * widest * level)
        else:
            want[a:b + 1] = np.minimum(j[a:b + 1], 0.02)
    ease = max(1, int(round(2 * fps / 24)))
    w = np.zeros(n)                                 # how much of the correction each frame takes: 1 inside, eased out
    for i in r["issues"]:
        a, b = (f - first for f in i["frames"])
        w[a:b + 1] = 1.0
        for k in range(1, ease + 1):
            f = 1 - k / (ease + 1)
            for x in (a - k, b + k):
                if 0 <= x < n:
                    w[x] = max(w[x], f * f * (3 - 2 * f))
                    want[x] = want[min(max(x, a), b)] if w[x] else want[x]
    out = j + (want - j) * w
    for k in keep:
        if 0 <= k < n:
            out[k] = j[k]
    step = 0.35                                     # performance.MAX_STEP: no shape snaps
    for k in range(1, n):
        if k not in keep:
            out[k] = min(max(out[k], out[k - 1] - step), out[k - 1] + step)
    return [round(float(x), 4) for x in np.clip(out, 0, 1)], r["issues"]
