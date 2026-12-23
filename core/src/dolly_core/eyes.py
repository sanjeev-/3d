"""Eyes that look alive (VISION.md's realism standard: "no dead eyes"): blinks and eye movement, proposed as a layer on
top of a character's face, never in place of it.

    layer = eye_layer(sampled, fps=24, seed=7)      # sampled: the face's eye channels and the head's yaw, per frame

``sampled`` is what the file already does, frame by frame (``blender/motion_check.py`` samples it): the ARKit eye
channels (``eyeBlinkLeft``, ``eyeLookInLeft``, ...) as they evaluate, and the head's yaw in degrees. The result is an
*additive* layer per channel (``blender/apply_eyes.py`` puts it on its own NLA track above the face's keys, which are
left exactly as they are, so muting the track gives the take back):

- **blinks close fully**: a blink the take already has (a peak of the lids) that stops short of closed is completed,
  at the same moment and with the same length;
- **blinks often enough**: where the face goes more than ``max_gap`` seconds without one, blinks are added at irregular
  intervals (2-6 s), each closing fast (about 80 ms), holding a moment, and opening slower (about 170 ms), and
  preferably as the head turns (people blink with a change of gaze);
- **eyes that move**: if the take's eyes barely move, small saccades (quick 2-frame jumps) between holds of 0.5-2.5 s
  are added, and the eyes lead a head turn (they arrive first); a take whose eyes already move is left to its own;
- **lids follow the gaze**: looking down lowers the upper lids a little.

The same seed gives the same layer. Nothing here decides a performance: it fills what a capture misses (Live Link
Face often under-reads blinks) and the filmmaker approves it, or mutes it, like any change.
"""
from __future__ import annotations

import math

import numpy as np

SIDES = ("Left", "Right")
LOOKS = ("eyeLookUpLeft", "eyeLookDownLeft", "eyeLookInLeft", "eyeLookOutLeft",
         "eyeLookUpRight", "eyeLookDownRight", "eyeLookInRight", "eyeLookOutRight")
CHANNELS = ("eyeBlinkLeft", "eyeBlinkRight") + LOOKS

DEFAULTS = {
    "blink_peak": 0.45,        # a lid peak above this is a blink the face already has ...
    "closed": 0.98,            # ... and it counts as closed above this
    "max_gap": 6.0,            # s: longest the eyes stay open before a blink is added
    "interval": (2.0, 6.0),    # s: between added blinks
    "close_s": 0.08, "hold_s": 0.04, "open_s": 0.17,
    "still_eyes": 0.08,        # the take's gaze moves less than this (look channel range): the eyes get saccades
    "saccade_hold": (0.5, 2.5),
    "saccade_x": 0.22, "saccade_y": 0.12,   # how far the eyes wander (look channel values)
    "saccade_frames": 2,
    "lead_s": 0.25,            # the eyes lead a head turn by this much ...
    "turn_step": 20.0,         # ... jumping ahead whenever the head has this many degrees still to turn
    "lead_gain": 1 / 35.0,     # look value per degree of head turn still to come (capped at 0.45)
    "lid_follow": 0.35,        # upper lids lower by this share of a downward look
}


def _smoother(q):
    q = np.clip(q, 0.0, 1.0)
    return q * q * q * (q * (6 * q - 15) + 10)


def blink_shape(fps: float, o: dict | None = None) -> np.ndarray:
    """One blink, frame by frame (0 open, 1 closed): a fast close, a short hold, a slower open."""
    o = dict(DEFAULTS, **(o or {}))
    c = max(2, round(o["close_s"] * fps))
    h = max(1, round(o["hold_s"] * fps))
    op = max(3, round(o["open_s"] * fps))
    close = _smoother(np.arange(1, c + 1) / c)
    opening = 1 - _smoother(np.arange(1, op + 1) / op)
    return np.concatenate([close, np.ones(h), opening])


def find_blinks(lids: np.ndarray, o: dict | None = None) -> list[dict]:
    """The blinks a face already has: {frame (peak, index), peak, start, end} for each peak of the lids."""
    o = dict(DEFAULTS, **(o or {}))
    out = []
    n = len(lids)
    i = 0
    while i < n:
        if lids[i] > o["blink_peak"]:
            j = i
            while j + 1 < n and lids[j + 1] > o["blink_peak"]:
                j += 1
            k = i + int(np.argmax(lids[i:j + 1]))
            a, b = i, j
            while a > 0 and lids[a - 1] < lids[a] and lids[a - 1] > 0.1:       # widen to where the lid starts to move
                a -= 1
            while b + 1 < n and lids[b + 1] < lids[b] and lids[b + 1] > 0.1:
                b += 1
            out.append({"frame": k, "peak": float(lids[k]), "start": a, "end": b})
            i = j + 1
        else:
            i += 1
    return out


def _gaze(sampled: dict, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Horizontal gaze (+: towards the character's left) and vertical (+: up), from the look channels."""
    g = lambda k: np.asarray(sampled.get(k) or [0.0] * n, float)[:n]
    x = ((g("eyeLookOutLeft") - g("eyeLookInLeft")) + (g("eyeLookInRight") - g("eyeLookOutRight"))) / 2
    y = ((g("eyeLookUpLeft") - g("eyeLookDownLeft")) + (g("eyeLookUpRight") - g("eyeLookDownRight"))) / 2
    return x, y


def _to_channels(x: np.ndarray, y: np.ndarray) -> dict:
    """Gaze back to the ARKit look channels (each eye: in/out from x, up/down from y)."""
    pos, neg = np.clip(x, 0, None), np.clip(-x, 0, None)
    up, down = np.clip(y, 0, None), np.clip(-y, 0, None)
    return {"eyeLookOutLeft": pos, "eyeLookInLeft": neg, "eyeLookInRight": pos, "eyeLookOutRight": neg,
            "eyeLookUpLeft": up, "eyeLookUpRight": up, "eyeLookDownLeft": down, "eyeLookDownRight": down}


def eye_layer(sampled: dict, fps: float = 24.0, seed: int = 7, **options) -> dict:
    """sampled: {"frames": N, "face": {channel: [value per frame]}, "head_yaw": [degrees per frame] | None}.
    Returns {"channels": {channel: [additive value per frame]}, "report": {...}} (channels the layer doesn't touch are
    left out). Values never push a channel past 1."""
    o = dict(DEFAULTS, **options)
    face = sampled.get("face") or {}
    n = int(sampled.get("frames") or len(next(iter(face.values()), [])))
    if n < 2:
        raise ValueError("Nothing to add eyes to: fewer than 2 frames.")
    rng = np.random.default_rng(seed)
    get = lambda k: np.asarray(face.get(k) or [0.0] * n, float)[:n]
    lid = {s: get(f"eyeBlink{s}") for s in SIDES}
    lids = (lid["Left"] + lid["Right"]) / 2
    yaw = np.asarray(sampled.get("head_yaw") or [0.0] * n, float)[:n]
    add = {k: np.zeros(n) for k in CHANNELS}
    report = {"frames": n, "fps": fps, "take_blinks": 0, "completed": [], "added": [], "saccades": 0,
              "eyes": "", "lids_follow": False}

    # --- the take's own blinks, completed to a full close at the same moment ---
    have = find_blinks(lids, o)
    report["take_blinks"] = len(have)
    for b in have:
        if b["peak"] >= o["closed"]:
            continue
        a, e, k = b["start"], b["end"], b["frame"]
        idx = np.arange(a, e + 1)
        shape = np.where(idx <= k, _smoother((idx - a + 1) / (k - a + 1)), 1 - _smoother((idx - k) / (e - k + 1)))
        for s in SIDES:
            add[f"eyeBlink{s}"][idx] = np.maximum(add[f"eyeBlink{s}"][idx], shape * (1 - lid[s][idx]))
        report["completed"].append(int(k))

    # --- blinks where the face goes too long without one, at irregular intervals, near head turns if any ---
    shape = blink_shape(fps, o)
    speed = np.abs(np.gradient(yaw)) * fps if n > 2 else np.zeros(n)
    peaks = sorted(b["frame"] for b in have)
    lo, hi = o["interval"]
    edges = [-int(rng.uniform(0.3, 1.5) * fps)] + peaks + [n + int(rng.uniform(0.3, 1.5) * fps)]
    for a, b in zip(edges, edges[1:]):
        if (b - a) / fps <= o["max_gap"]:
            continue
        t = a
        while True:
            t += int(round(rng.uniform(lo, hi) * fps))
            if (b - t) / fps < lo * 0.75 or t >= n - len(shape):
                break
            w = max(1, int(0.6 * fps))                       # snap to a head turn nearby (blinks come with gaze shifts)
            win = slice(max(0, t - w), min(n - len(shape), t + w))
            if speed[win].size and speed[win].max() > 40:
                t = win.start + int(np.argmax(speed[win]))
            if t < 0:
                continue
            idx = np.arange(t, min(n, t + len(shape)))
            for s in SIDES:
                add[f"eyeBlink{s}"][idx] = np.maximum(add[f"eyeBlink{s}"][idx], shape[:len(idx)] * (1 - lid[s][idx]))
            report["added"].append(int(t + int(np.argmax(shape))))

    # --- eye movement: saccades and holds when the take's eyes are still, leading the head's turns ---
    gx, gy = _gaze(face, n)
    still = max(np.ptp(gx), np.ptp(gy)) < o["still_eyes"]
    if still:
        x, y = np.zeros(n), np.zeros(n)
        t, cx, cy = 0, 0.0, 0.0
        while t < n:
            hold = int(round(rng.uniform(*o["saccade_hold"]) * fps))
            nx, ny = rng.uniform(-1, 1) * o["saccade_x"], rng.uniform(-1, 1) * o["saccade_y"]
            m = o["saccade_frames"]
            ramp = _smoother(np.arange(1, m + 1) / m)
            seg = slice(t, min(n, t + m))
            x[seg], y[seg] = (cx + (nx - cx) * ramp)[: seg.stop - seg.start], (cy + (ny - cy) * ramp)[: seg.stop - seg.start]
            rest = slice(min(n, t + m), min(n, t + m + hold))
            x[rest], y[rest] = nx, ny
            cx, cy, t = nx, ny, t + m + hold
            report["saccades"] += 1
        # a head turn: the eyes jump ahead to where the head is going, then counter-turn while it catches up
        lead = int(round(o["lead_s"] * fps))
        goal = np.empty(n)
        g, i, m = float(yaw[0]), 0, o["saccade_frames"]
        while i < n:
            target = float(yaw[min(n - 1, i + lead)])
            if abs(target - g) > o["turn_step"]:
                ramp = _smoother(np.arange(1, m + 1) / m)
                seg = goal[i:i + m]
                seg[:] = (g + (target - g) * ramp)[:len(seg)]
                g, i = target, i + m
                continue
            goal[i] = g
            i += 1
        x = x + 0.45 * np.tanh((goal - yaw) * o["lead_gain"] / 0.45)      # a soft cap: never pinned to one side
        report["eyes"] = "the take's eyes barely move: saccades and holds added, leading the head's turns"
        look = _to_channels(x, y)
        for k in LOOKS:
            add[k] = np.clip(look[k], 0, None)
    else:
        report["eyes"] = "the take's eyes already move: left as performed"

    # --- lids follow the gaze: looking down lowers the upper lids ---
    _, ty = _gaze({k: (get(k) + add[k]).tolist() for k in LOOKS}, n)
    down = np.clip(-ty, 0, None)
    if down.max() > 0.02:
        report["lids_follow"] = True
        for s in SIDES:
            add[f"eyeBlink{s}"] = np.maximum(add[f"eyeBlink{s}"], o["lid_follow"] * down * (1 - lid[s]))

    out = {}
    for k, v in add.items():
        v = np.clip(np.minimum(v, 1 - get(k)), 0, None)
        if v.max() > 1e-4:
            out[k] = [round(float(x), 4) for x in v]
    report["channels"] = sorted(out)
    return {"channels": out, "report": report}


def summary(report: dict) -> str:
    fps = report.get("fps") or 24
    bits = []
    if report["completed"]:
        bits.append(f"{len(report['completed'])} of the take's {report['take_blinks']} blinks now close fully")
    if report["added"]:
        bits.append(f"{len(report['added'])} blinks added (frames {', '.join(str(f + 1) for f in report['added'][:6])}"
                    + ("…" if len(report["added"]) > 6 else "") + ")")
    if report["saccades"]:
        bits.append(f"{report['saccades']} eye movements (saccades and holds)")
    if report["lids_follow"]:
        bits.append("lids follow the gaze down")
    if not bits:
        return f"The eyes already blink and move ({report['take_blinks']} blinks in {report['frames'] / fps:.0f} s): nothing to add."
    return "; ".join(bits) + "."


def stare_check(face: dict, head_yaw: list | None, fps: float, max_open_s: float = 8.0, turn_deg: float = 25.0,
                still_eyes: float = 0.03) -> list[dict]:
    """Dead eyes, for the motion check: no blink for more than ``max_open_s``, or the eyes fixed while the head turns
    by more than ``turn_deg`` within a second. Issues in the motion check's format (frames are clip indices)."""
    n = len(face.get("eyeBlinkLeft") or face.get("eyeBlinkRight") or [])
    if n < 2:
        return []
    get = lambda k: np.asarray(face.get(k) or [0.0] * n, float)[:n]
    lids = (get("eyeBlinkLeft") + get("eyeBlinkRight")) / 2
    issues = []
    closes = [b["frame"] for b in find_blinks(lids, {"blink_peak": 0.8})]
    edges = [0] + closes + [n - 1]
    worst = max(((b - a, a, b) for a, b in zip(edges, edges[1:])), default=(0, 0, 0))
    if worst[0] / fps > max_open_s:
        issues.append({"kind": "dead_stare", "joint": "eyes", "frame": int(worst[1]), "value": round(worst[0] / fps, 1), "unit": "s",
                       "severity": "medium", "frames": [int(worst[1]), int(worst[2])],
                       "text": f"no blink for {worst[0] / fps:.0f} s" + (" (never blinks)" if not closes else "")})
    if head_yaw is not None and len(head_yaw) >= n:
        yaw = np.asarray(head_yaw, float)[:n]
        gx, gy = _gaze(face, n)
        w = max(2, int(round(fps)))
        i = 0
        while i + w < n:
            turn = abs(yaw[i + w] - yaw[i])
            if turn > turn_deg and max(np.ptp(gx[i:i + w + 1]), np.ptp(gy[i:i + w + 1])) < still_eyes:
                issues.append({"kind": "fixed_eyes", "joint": "eyes", "frame": int(i), "value": round(float(turn), 0), "unit": "deg",
                               "severity": "medium", "frames": [int(i), int(i + w)],
                               "text": f"the eyes stay fixed while the head turns {turn:.0f}°"})
                i += w
            else:
                i += 1
    return issues
