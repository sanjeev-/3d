"""Ease a walk's knees through each heel strike (VISION.md, the realism standard: "no popping").

The base models' walk keys its feet on IK controllers, one key a frame. In the approach to each heel strike the
controller is still moving at full swing speed on the frame before the heel lands and stops dead on it, so the knee
is still straightening fast when the foot lands and starts bending the very next frame: a 9–10° jump, +10° then
−5° (the motion check's ``joint_pop`` at frames 19, 37, 55, 73 and 91 of the base male's walk, measured 2027-01-01).

``plan(samples, controls)`` finds those strikes from the motion check's samples (a heel landing, with the knee's
sharp stop there) and re-keys the foot controller over the few frames before each one, a cubic (Hermite) curve from
where the swing was to where the heel lands, arriving at the speed the foot has once it's down. The strike frame and
everything after it keep their keys, so the plant, and so the foot's slide, is unchanged; the knee slows into the
contact instead of slamming into it. Proposes only: the keys come back as a plan for ``blender/contact_ease.py``,
whose result is a change the filmmaker approves.

    controls = {"R": {"bone": "cont_ik_fk_R Thigh 1.003", "first": 1,
                      "location": [[x, y, z], ...], "rotation_quaternion": [[w, x, y, z], ...]}, "L": {...}}
    p = plan(samples, controls)        # {"bones": {bone: {"frames": [...], "location": [...], ...}}, "strikes": [...]}
"""
from __future__ import annotations

import numpy as np

from . import motioncheck as mc

DEFAULTS = {
    "window": 4,              # frames before the strike that are re-keyed (about 0.17 s at 24 fps)
    "jolt_deg": 10.0,         # a knee whose speed changes more than this (°/frame, frame to frame) at a strike is eased
    "search": 3,              # frames around a heel's landing where its strike is looked for
    "flat_window": 6,         # frames: a forefoot is lowered from a heel strike at most this far before it lands
}
CHANNELS = ("location", "rotation_quaternion")


def _hermite(p0, v0, p1, v1, n: int) -> np.ndarray:
    """Values at 1 .. n-1 of n frames from p0 (moving at v0 per frame) to p1 (arriving at v1 per frame)."""
    t = np.arange(1, n)[:, None] / n
    h00, h10 = 2 * t**3 - 3 * t**2 + 1, t**3 - 2 * t**2 + t
    h01, h11 = -2 * t**3 + 3 * t**2, t**3 - t**2
    return h00 * p0 + h10 * v0 * n + h01 * p1 + h11 * v1 * n


def knee_angles(samples: dict, side: str) -> np.ndarray | None:
    J = samples.get("joints") or {}
    if not all(f"{side} {x}" in J for x in ("hip", "knee", "ankle")):
        return None
    return mc._angle(*(mc._arr(J[f"{side} {x}"]) for x in ("hip", "knee", "ankle")))


def jolts(angle: np.ndarray) -> np.ndarray:
    """How sharply the knee's speed changes at each frame (°/frame per frame; 0 at the ends)."""
    out = np.zeros(len(angle))
    if len(angle) >= 3:
        out[1:-1] = np.abs(np.diff(angle, 2))
    return out


def strikes(samples: dict, **options) -> list[dict]:
    """Heel strikes where the knee jolts: [{"side", "frame" (the file's frame), "index" (clip index), "jolt"}]. A
    strike is the frame of sharpest change in the knee's speed within ``search`` frames of the heel landing (the start
    of its contact), kept when that change is over ``jolt_deg``."""
    o = {**mc.DEFAULTS, **DEFAULTS, **options}
    J = samples.get("joints") or {}
    fps, first = float(samples.get("fps") or 24.0), int(samples.get("first") or 1)
    out = []
    for s in mc.SIDES:
        heel = J.get(f"{s} heel", J.get(f"{s} ankle"))
        ang = knee_angles(samples, s)
        if heel is None or ang is None:
            continue
        j = jolts(ang)
        for a, _ in mc.contacts(mc._arr(heel), fps, o):
            lo, hi = max(1, a - o["search"]), min(len(j) - 2, a + o["search"])
            if hi < lo:
                continue
            k = lo + int(np.argmax(j[lo:hi + 1]))
            if j[k] > o["jolt_deg"] and not any(x["side"] == s and abs(x["index"] - k) < 2 for x in out):
                out.append({"side": s, "frame": first + k, "index": k, "jolt": round(float(j[k]), 1)})
    return sorted(out, key=lambda x: (x["frame"], x["side"]))


def jolt_near(samples: dict, side: str, frame: int, **options) -> float | None:
    """The knee's sharpest change of speed within ``search`` frames of ``frame`` (the file's frame): how a strike
    reads after easing, wherever its sharpest frame moved to."""
    o = {**DEFAULTS, **options}
    ang = knee_angles(samples, side)
    if ang is None:
        return None
    k = frame - int(samples.get("first") or 1)
    lo, hi = max(0, k - o["search"]), min(len(ang) - 1, k + o["search"])
    return round(float(jolts(ang)[lo:hi + 1].max()), 1) if hi >= lo else None


def ease(values: np.ndarray, end: int, window: int, leave: bool = False) -> np.ndarray | None:
    """The values (per frame, a channel's components) at end-window+1 .. end-1, eased into ``end`` (arriving at the
    speed they have after it), or None when there aren't frames enough around it. The curve leaves end-window at the
    speed it had coming in, or with ``leave`` at the speed it had going out (from a heel strike, which is a kink)."""
    a = end - window
    if a < (0 if leave else 1) or window < 2 or end + 1 >= len(values):
        return None
    v0 = values[a + 1] - values[a] if leave else values[a] - values[a - 1]
    return _hermite(values[a], v0, values[end], values[end + 1] - values[end], window)


def flats(samples: dict, **options) -> list[dict]:
    """Forefoot landings that slap (motioncheck.slaps on the ball of each foot): [{"side", "frame", "index", "mm"}]."""
    o = {**mc.DEFAULTS, **DEFAULTS, **options}
    J = samples.get("joints") or {}
    fps, first = float(samples.get("fps") or 24.0), int(samples.get("first") or 1)
    out = []
    for s in mc.SIDES:
        ball = J.get(f"{s} ball", J.get(f"{s} toe"))
        if ball is not None:
            out += [{"side": s, "frame": first + x["index"], "index": x["index"], "mm": x["mm"]}
                    for x in mc.slaps(mc._arr(ball), fps, o)]
    return sorted(out, key=lambda x: (x["frame"], x["side"]))


def drop_at(samples: dict, side: str, frame: int) -> float | None:
    """How far (mm) the ball of the foot drops into ``frame``: how a forefoot landing reads after easing."""
    J = samples.get("joints") or {}
    ball = J.get(f"{side} ball", J.get(f"{side} toe"))
    k = frame - int(samples.get("first") or 1)
    if ball is None or not 1 <= k < len(ball):
        return None
    b = mc._arr(ball)
    return round(float(b[k - 1, 2] - b[k, 2]) * 1000, 1)


def _eased(c: dict, k: int, w: int, leave: bool) -> dict | None:
    """Each keyed channel of controller ``c`` eased into clip index ``k`` over ``w`` frames ({} when it keys none,
    None when there isn't room)."""
    new = {}
    for ch in CHANNELS:
        if ch not in c:
            continue
        raw = np.asarray(c[ch], dtype=float)
        v = raw.copy()
        if ch == "rotation_quaternion":               # one hemisphere, so the curve doesn't swing the long way
            for i in range(1, len(v)):
                if np.dot(v[i], v[i - 1]) < 0:
                    v[i] = -v[i]
        e = ease(v, k, w, leave)
        if e is None:
            return None
        if ch == "rotation_quaternion":               # unit, and written the way the key it replaces was
            e /= np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-9)
            e *= np.where(np.einsum("ij,ij->i", e, raw[k - w + 1:k]) < 0, -1.0, 1.0)[:, None]
        new[ch] = e
    return new


def plan(samples: dict, controls: dict, **options) -> dict:
    """The foot controllers' new keys: {"bones": {bone: {"frames": [...], channel: [[...], ...]}}, "strikes": [...],
    "flats": [...], "window": n}. ``controls`` {side: {"bone", "first", channel: per-frame values}} are the
    controllers' values on every frame of the walk (as it evaluates), from ``first``.

    Each heel strike that jolts the knee is eased over the ``window`` frames before it. Each forefoot that slaps down
    is lowered into its landing from the heel strike before it (when one is ``flat_window`` frames or fewer before;
    else over the ``flat_window`` frames before the landing), leaving the strike at the speed the foot had going out
    of it, so the two curves meet there smoothly. Landings and strikes keep their own keys. Anything without a
    controller, or too near the walk's ends, is listed with ``"skipped"``."""
    o = {**DEFAULTS, **options}
    w = int(o["window"])
    found, slapped = strikes(samples, **options), flats(samples, **options)
    landed = {s: [x["index"] for x in mc_landings(samples, s, o)] for s in mc.SIDES}
    bones: dict = {}

    def put(item, c, k, n, leave):
        new = _eased(c, k, n, leave)
        if not new:
            item["skipped"] = "too near the start or end of the walk" if new is None else "no keyed channels"
            return
        b = bones.setdefault(c["bone"], {"frames": []})
        frames = [item["frame"] - n + i for i in range(1, n)]
        if set(frames) & set(b["frames"]):
            item["skipped"] = "overlaps another eased contact"
            return
        b["frames"] += frames
        for ch, e in new.items():
            b.setdefault(ch, []).extend([[round(float(x), 6) for x in row] for row in e])
        item["frames"] = [frames[0], frames[-1]]

    for st in found:
        c = controls.get(st["side"])
        if not c:
            st["skipped"] = "no foot controller"
            continue
        put(st, c, st["frame"] - int(c.get("first", samples.get("first", 1))), w, False)
    for fl in slapped:
        c = controls.get(fl["side"])
        if not c:
            fl["skipped"] = "no foot controller"
            continue
        k = fl["frame"] - int(c.get("first", samples.get("first", 1)))
        before = [i for i in landed[fl["side"]] if 1 < fl["index"] - i <= o["flat_window"]]
        n = fl["index"] - max(before) if before else min(int(o["flat_window"]), k)   # from the clip's first frame at most
        fl["from"] = fl["frame"] - n
        put(fl, c, k, n, bool(before) or k == n)
    return {"bones": bones, "strikes": found, "flats": slapped, "window": w}


def mc_landings(samples: dict, side: str, o: dict) -> list[dict]:
    """Where the heel lands (the strike found by ``strikes`` if it jolted, else the heel's sharpest knee change near
    its landing): [{"index"}], for where a forefoot's lowering starts."""
    return [x for x in strikes(samples, **{**o, "jolt_deg": -1.0}) if x["side"] == side]


def summary(p: dict) -> str:
    done = [s for s in p["strikes"] if not s.get("skipped")]
    flat = [f for f in p.get("flats", []) if not f.get("skipped")]
    if not done and not flat:
        return "no heel strike jolts the knee and no forefoot slaps down: nothing to ease"
    parts = []
    if done:
        by = {s: [x["frame"] for x in done if x["side"] == s] for s in mc.SIDES}
        where = "; ".join(f"{mc.SIDE_WORD[s]} heel at frames {', '.join(map(str, f))}" for s, f in by.items() if f)
        parts.append(f"eased {len(done)} heel strike{'s' if len(done) != 1 else ''} over the {p['window'] - 1} frames "
                     f"before each ({where})")
    if flat:
        by = {s: [x["frame"] for x in flat if x["side"] == s] for s in mc.SIDES}
        where = "; ".join(f"{mc.SIDE_WORD[s]} at frames {', '.join(map(str, f))}" for s, f in by.items() if f)
        parts.append(f"lowered {len(flat)} forefoot landing{'s' if len(flat) != 1 else ''} from the heel strike ({where})")
    return "; ".join(parts) + "; every strike and plant keeps its keys"
