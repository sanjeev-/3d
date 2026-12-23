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


# How strongly each mouth shape holds against its neighbours (coarticulation) and how far its influence spreads (s),
# after Cohen & Massaro's dominance model: lip closures and lip-teeth contacts win, rounding spreads to the sounds
# around it, and tongue consonants (L, S, TH, ...) mostly take the shape of the vowels beside them.
DOMINANCE = {"MBP": (6.0, 0.035), "FV": (3.0, 0.04), "WQ": (1.6, 0.08), "U": (1.3, 0.07), "O": (1.2, 0.07),
             "AI": (1.0, 0.06), "E": (1.0, 0.06), "L": (0.45, 0.035), "S": (0.5, 0.035), "TH": (0.6, 0.035),
             "etsh": (0.7, 0.04), "REST": (1.0, 0.09)}
JAW_LEAD = 0.04          # s: the jaw moves ahead of the lips
MAX_STEP = 0.35          # most any mouth shape changes in one frame (24 fps), so nothing snaps
CLOSED = {"jawOpen": 0.03}                                   # at an M, B or P: the jaw nearly shut ...
OPENERS = ("mouthLowerDownLeft", "mouthLowerDownRight", "mouthUpperUpLeft", "mouthUpperUpRight", "mouthFunnel",
           "mouthStretchLeft", "mouthStretchRight", "tongueOut", "mouthShrugUpper")   # ... and nothing parting the lips


def _segments(words: list[dict], gap: float) -> list[tuple[float, float, str]]:
    """Phoneme events with rests in the pauses longer than ``gap`` (and before the first word and after the last)."""
    events = phoneme_events(words)
    if not events:
        return []
    out = [(max(0.0, events[0][0] - 0.4), events[0][0], "REST")]
    for ev, nxt in zip(events, events[1:] + [None]):
        out.append(ev)
        if nxt is None:
            out.append((ev[1], ev[1] + 0.4, "REST"))
        elif nxt[0] - ev[1] > gap:
            out.append((ev[1], nxt[0], "REST"))
    return out


def _blend(segs, ts, channel_targets):
    """Each channel at times ts: the dominance-weighted mix of every sound's target (they overlap: coarticulation)."""
    import numpy as np
    num = {c: np.zeros(len(ts)) for c in MOUTH_CHANNELS}
    den = np.full(len(ts), 1e-6)
    for (s0, e0, vis), tgt in zip(segs, channel_targets):
        a, tau = DOMINANCE.get(vis, (1.0, 0.05))
        c0, half = (s0 + e0) / 2, max(0.0, (e0 - s0) / 2)
        d = np.maximum(0.0, np.abs(ts - c0) - half * 0.6)        # full strength across most of the sound itself
        dom = a * np.exp(-(d / (tau + 0.25 * half)) ** 2)
        den += dom
        for c, v in tgt.items():
            num[c] += dom * v
    return {c: num[c] / den for c in MOUTH_CHANNELS}


def lipsync_channels(words: list[dict], fps: float, *, gap: float = 0.12, smooth: int = 1) -> tuple[int, dict]:
    """Per-frame ARKit mouth channel values from t=0 (the audio's first sample) to its last word.
    Returns (frames, {channel: [values]}).

    Reads as speech, not a sequence of poses: each sound's shape blends into its neighbours (a dominance model:
    closures and lip contacts hold, tongue consonants borrow the vowels around them), the jaw leads the lips by
    ``JAW_LEAD``, every M, B and P closes the lips fully on its sound, the mouth relaxes to rest through pauses
    longer than ``gap`` seconds, and no shape changes by more than ``MAX_STEP`` in a frame. ``smooth`` is kept for
    callers; the blend itself is the smoothing."""
    import numpy as np
    segs = _segments(words, gap)
    if not segs:
        return 0, {}
    frames = int(segs[-2][1] * fps) + int(0.3 * fps)
    ts = np.arange(frames) / fps
    targets = [_expand(VISEME_ARKIT.get(vis, {})) for _, _, vis in segs]
    lips = _blend(segs, ts, targets)
    jaw = _blend(segs, ts + JAW_LEAD, targets)["jawOpen"]        # the jaw arrives first
    ch = dict(lips, jawOpen=jaw)
    # closures: the lips meet on every M, B, P (at the frame nearest its middle), and the shapes that part them
    # can only rise from there as fast as MAX_STEP allows
    for s0, e0, vis in segs:
        if vis != "MBP":
            continue
        k = min(frames - 1, int(round((s0 + e0) / 2 * fps)))
        dist = np.abs(np.arange(frames) - k)
        for c, closed in list(CLOSED.items()) + [(c, 0.0) for c in OPENERS]:
            ch[c] = np.minimum(ch[c], closed + MAX_STEP * 0.85 * dist)
        for c in ("mouthPressLeft", "mouthPressRight"):
            ch[c] = np.maximum(ch[c], np.clip(0.6 - MAX_STEP * 0.85 * dist, 0, None))
    out = {}
    for c in MOUTH_CHANNELS:
        v = np.clip(ch[c], 0.0, 1.0)
        for k in range(1, frames):                              # no snapping, whatever the speed of the speech
            v[k] = min(max(v[k], v[k - 1] - MAX_STEP), v[k - 1] + MAX_STEP)
        v[v < 0.004] = 0.0
        out[c] = [round(float(x), 4) for x in v]
    return frames, out


def lipsync_report(words: list[dict], fps: float, channels: dict, offset: int = 0) -> dict:
    """How the lip sync reads: each M/B/P and whether the lips close on it (the frame of its sound, within a frame),
    and the biggest change of any shape in one frame. ``offset``: frame index of t=0 in ``channels``."""
    closures = []
    for s0, e0, vis in phoneme_events(words):
        if vis != "MBP":
            continue
        k = offset + int(round((s0 + e0) / 2 * fps))
        near = [j for j in (k - 1, k, k + 1) if 0 <= j < len(channels["jawOpen"])]
        shut = [j for j in near if channels["jawOpen"][j] <= 0.05 and min(channels["mouthPressLeft"][j], channels["mouthPressRight"][j]) >= 0.4]
        closures.append({"frame": k, "closed": bool(shut), "off_by": min((abs(j - k) for j in shut), default=None)})
    step = max((abs(b - a) for v in channels.values() for a, b in zip(v, v[1:])), default=0.0)
    return {"closures": closures, "closed": sum(c["closed"] for c in closures), "max_step": round(step, 3)}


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
