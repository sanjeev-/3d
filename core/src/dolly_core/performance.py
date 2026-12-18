"""Dialogue audio, lip sync and face takes for a shot (shared by Django and the workers).

Mechanical, not creative: words come from the audio (Whisper), mouth shapes from the words' phonemes, face and head
motion from a Live Link Face take. The performance is the actor's; Dolly only transfers it.

marionette already has the building blocks (transcribe.py, phonemes.py, face_arkit.py, mocap.py); they're loaded by
file path so the workers don't need marionette's own dependencies.
"""
from __future__ import annotations

import difflib
import importlib.util
import os
import re
from pathlib import Path

_HERE = Path(__file__).resolve()
MARIONETTE_SRC = Path(os.environ.get("DOLLY_MARIONETTE_SRC") or _HERE.parents[3] / "marionette" / "src" / "marionette")
_cache: dict = {}


def marionette(name: str):
    """marionette/<name>.py as a module, without importing the marionette package."""
    if name not in _cache:
        spec = importlib.util.spec_from_file_location(f"marionette_{name}", MARIONETTE_SRC / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _cache[name] = mod
    return _cache[name]


# ---------- aligning the audio's words with the script ----------
def _tok(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower().replace("’", "'"))


def align(words: list[dict], lines: list[dict]) -> dict:
    """``words``: [{text, start, end}] from Whisper. ``lines``: the shot's dialogue, [{element, speaker, text}].
    Returns {"lines": [{element, speaker, text, start, end, matched}], "words": [{text, start, end, element}]} where
    matched is the share of the line's words heard in the audio (None times if not heard)."""
    heard = [(i, t) for i, w in enumerate(words) for t in _tok(w["text"])[:1]]
    script = [(j, t) for j, ln in enumerate(lines) for t in _tok(ln["text"])]
    sm = difflib.SequenceMatcher(a=[t for _, t in heard], b=[t for _, t in script], autojunk=False)
    word_line, hits = {}, {}
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            wi, lj = heard[a + k][0], script[b + k][0]
            word_line[wi] = lj
            hits.setdefault(lj, []).append(wi)
    out_lines = []
    for j, ln in enumerate(lines):
        ws = sorted(hits.get(j, []))
        n_words = max(1, len(_tok(ln["text"])))
        out_lines.append({**ln, "start": words[ws[0]]["start"] if ws else None, "end": words[ws[-1]]["end"] if ws else None,
                          "matched": round(len(ws) / n_words, 2)})
    out_words = [{"text": w["text"], "start": w["start"], "end": w["end"],
                  "element": lines[word_line[i]]["element"] if i in word_line else None} for i, w in enumerate(words)]
    return {"lines": out_lines, "words": out_words}


# ---------- lip sync: words -> phonemes -> visemes -> ARKit mouth channels ----------
MOUTH_CHANNELS = ("jawOpen", "mouthClose", "mouthFunnel", "mouthPucker", "mouthStretchLeft", "mouthStretchRight",
                  "mouthSmileLeft", "mouthSmileRight", "mouthPressLeft", "mouthPressRight", "mouthRollLower",
                  "mouthRollUpper", "mouthUpperUpLeft", "mouthUpperUpRight", "mouthLowerDownLeft", "mouthLowerDownRight",
                  "mouthShrugUpper", "tongueOut")

# Preston Blair visemes (marionette.phonemes) as ARKit weights. Symmetric shapes are split left/right.
VISEME_ARKIT = {
    "REST": {},
    "AI": {"jawOpen": .62, "mouthLowerDown": .35, "mouthStretch": .15},
    "E": {"jawOpen": .35, "mouthStretch": .4, "mouthSmile": .2, "mouthLowerDown": .2},
    "O": {"jawOpen": .45, "mouthFunnel": .65, "mouthPucker": .2},
    "U": {"jawOpen": .15, "mouthPucker": .7, "mouthFunnel": .35},
    "MBP": {"mouthPress": .55, "mouthRollLower": .25, "mouthRollUpper": .15},
    "FV": {"jawOpen": .08, "mouthRollLower": .6, "mouthUpperUp": .2},
    "L": {"jawOpen": .3, "mouthLowerDown": .2},
    "WQ": {"jawOpen": .12, "mouthPucker": .85, "mouthFunnel": .4},
    "S": {"jawOpen": .1, "mouthStretch": .3, "mouthSmile": .12},
    "TH": {"jawOpen": .2, "tongueOut": .35},
    "etsh": {"jawOpen": .2, "mouthFunnel": .45, "mouthShrugUpper": .2},
}


def _expand(weights: dict) -> dict:
    out = {}
    for k, v in weights.items():
        if k + "Left" in MOUTH_CHANNELS:
            out[k + "Left"] = out[k + "Right"] = v
        else:
            out[k] = v
    return out


VOWEL = re.compile(r"^(AA|AE|AH|AO|AW|AY|EH|ER|EY|IH|IY|OW|OY|UH|UW)")


def phoneme_events(words: list[dict]) -> list[tuple[float, float, str]]:
    """(start, end, viseme) per phoneme: each word's time is shared out by phoneme weight (vowels longer)."""
    ph = marionette("phonemes")
    events = []
    for w in words:
        text = re.sub(r"[^A-Za-z']", "", w["text"])
        if not text:
            continue
        phones = [p for p in ph.text_to_phonemes(text) if p.strip()]
        if not phones:
            continue
        weights = [1.6 if VOWEL.match(p) else 1.0 for p in phones]
        t, span = w["start"], max(0.04, w["end"] - w["start"])
        for p, wt in zip(phones, weights):
            d = span * wt / sum(weights)
            vis = ph.phonemes_to_visemes([p])[0]
            events.append((t, t + d, getattr(vis, "value", str(vis))))
            t += d
    return events


def lipsync_channels(words: list[dict], fps: float, *, gap: float = 0.12, smooth: int = 1) -> tuple[int, dict]:
    """Per-frame ARKit mouth channel values from t=0 (the audio's first sample) to its last word.
    Returns (frames, {channel: [values]}). The mouth rests in pauses longer than ``gap`` seconds."""
    events = phoneme_events(words)
    if not events:
        return 0, {}
    frames = int(events[-1][1] * fps) + int(0.3 * fps)
    raw = {c: [0.0] * frames for c in MOUTH_CHANNELS}
    j = 0
    for k in range(frames):
        t = k / fps
        while j + 1 < len(events) and events[j][1] <= t:
            j += 1
        s, e, vis = events[j]
        if t < s - gap or t > e + gap:
            vis = "REST"                                     # a pause
        for c, v in _expand(VISEME_ARKIT.get(vis, {})).items():
            raw[c][k] = v
    if smooth:                                               # coarticulation: blend each frame with its neighbours
        for c, vals in raw.items():
            raw[c] = [sum(vals[max(0, k - smooth):k + smooth + 1]) / len(vals[max(0, k - smooth):k + smooth + 1])
                      for k in range(frames)]
    return frames, raw


# ---------- face takes (Live Link Face) ----------
def face_take_channels(csv_path, *, fps: float, take_fps: float = 60.0, calibrate: bool = True, gains: dict | None = None,
                       trim: tuple[float, float] | None = None) -> dict:
    """Per-frame ARKit channels (at the shot's fps) and head rotations from a Live Link Face CSV.

    Returns {"frames", "channels": {name: [values]}, "head": [[3x3]...] | None, "seconds"}. Head rotation is kept only
    if the take actually moved (Live Link Face writes zeros when head tracking is off)."""
    fa = marionette("face_arkit")
    times, ch = fa.read_live_link_csv(csv_path, fps=take_fps)
    if trim:
        times, ch = fa.trim_take(times, ch, *trim)
    if calibrate:
        ch = fa.calibrate_neutral(ch)
    frames = int(times[-1] * fps) + 1
    out = {}
    gains = gains or {}
    for name in fa.ARKIT_52:
        if name in ch:
            g = gains.get(name, 1.0)
            out[name] = [min(1.0, max(0.0, v * g)) for v in fa.resample(times, ch[name], fps, frames)]
    head = None
    if all(h in ch for h in fa.HEAD_CHANNELS):
        yaw, pitch, roll = fa.head_angles(ch)
        if max(max(map(abs, a)) for a in (yaw, pitch, roll)) > 0.02:          # about 1 degree: it was tracked
            ys, ps, rs = (fa.resample(times, a, fps, frames) for a in (yaw, pitch, roll))
            head = [fa.head_rotation(y, p, r) for y, p, r in zip(ys, ps, rs)]
    return {"frames": frames, "channels": out, "head": head, "seconds": times[-1]}


# what sh010's take used: a stronger jaw, softer lips (Live Link Face under-reads the jaw)
DEFAULT_FACE_GAINS = {"jawOpen": 2.5, **{c: 0.6 for c in ("mouthClose", "mouthFunnel", "mouthPucker", "mouthRollLower",
                                                          "mouthRollUpper", "mouthShrugLower", "mouthShrugUpper",
                                                          "mouthPressLeft", "mouthPressRight")}}
