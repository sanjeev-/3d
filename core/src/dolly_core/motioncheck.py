"""Motion check (VISION.md, the realism standard: "no foot sliding, no stiff joints, no popping"): numbers about a rig's
animation, from the world positions of its joints frame by frame. Report only: it measures, it never changes motion.

The samples come from Blender (``blender/motion_check.py``, which reads the base models' rig) or from anywhere else
with the same joints:

    {"fps": 24, "first": 1, "joints": {"hips": [[x, y, z], ...], "L hip": ..., "L knee": ..., "L ankle": ...,
     "L toe": ..., "L heel": ..., "L ball": ..., "L shoulder": ..., "L elbow": ..., "L wrist": ..., and the same for "R"}}

"heel" and "ball" are the points of the sole that touch the ground (under the ankle and the toe joint); without them
the ankle and toe joints stand in, which reads a heel-to-toe roll as a little slide.

World units are metres, Z up. ``check(samples)`` measures:

- foot contacts: frames where the heel or the ball of the foot is down and not landing or lifting off, per foot;
- foot slide: how far a planted point moves along the ground while it's planted (mm);
- toe drags: a swinging foot's ball within 6 mm of the floor (touching it) while it moves faster than 0.4 m/s, outside its
  plants, for two frames or more (it scuffs instead of clearing the floor);
- an arm with its leg: while the body travels, an arm whose forward swing moves with its own side's leg (not against
  it) for longer than about a stride (robotic; a walk's arms swing against their own side's legs);
- foot slaps: a forefoot (the ball) that lands still dropping fast, not slowing into the floor (it slaps down
  instead of being lowered after the heel strikes);
- joint pops: a knee or elbow angle, or a joint's position, that jumps between frames far more than the frames
  around it (a spike in acceleration);
- IK flips: a knee bending backwards (behind the hip-ankle line against the way the foot points);
- hands inside the body (with ``"body"``: the torso and thighs as capsules between joints, measured from the
  character's mesh): a wrist 2 cm or more inside one, or a fingertip ("thumb", "index", "pinky") 3.5 cm, for more
  than a frame (a hand resting on the body presses into it a little: that isn't flagged);
- stiff joints: while the body travels or turns, a knee, an elbow, an arm's swing, a leg's swing, the spine (its bend
  and the shoulders' twist against the hips) or the head's turn against the hips that barely moves for more than
  about a second ("left arm doesn't swing, frames 20–68"); a body standing still isn't judged;
- hips travel: path, net distance, speed, and the vertical bob;
- dead eyes (with ``"face"``: the ARKit eye channels per frame, and ``"head_yaw"`` in degrees): no blink for more than
  8 s, or the eyes fixed while the head turns (``dolly_core.eyes.stare_check``);
- the mouth against the voice (with ``"mouth"``: {"jawOpen": per frame}, and ``"voice"``: a take's loudness,
  ``dolly_core.lipcheck``, with ``"start"``, the frame of its t=0): a mouth shut on a loud sound, or open in silence,
  for more than about a quarter of a second.

and lists the issues in plain words ("left foot slides 14 mm at frame 40").
"""
from __future__ import annotations

import numpy as np

SIDES = ("L", "R")
SIDE_WORD = {"L": "left", "R": "right"}
LIMBS = {"knee": ("hip", "knee", "ankle"), "elbow": ("shoulder", "elbow", "wrist")}

DEFAULTS = {
    "contact_height": 0.01,       # m above that point's own lowest height (5th percentile) to count as down
    "contact_speed": 0.15,        # m/s: a run's first and last frames moving faster than this are landing/lifting off
    "min_contact": 3,             # frames
    "slide_warn_mm": 10.0,        # a planted point moving more than this is a slide
    "slide_high_mm": 30.0,
    "slap_speed": 0.3,            # m/s: the forefoot still dropping this fast on the frame it lands ...
    "slap_share": 0.7,            # ... and at this share or more of its fastest drop on the way down: it slaps
    "drag_m": 0.006,              # a swinging foot's ball this close to its floor (touching: real gait clears ~1.5 cm) ...
    "drag_speed": 0.4,            # ... while moving faster than this (m/s) along the ground ...
    "drag_frames": 2,             # ... for this many frames in a row, outside its plants: the toe drags
    "swing_window_s": 1.2,        # an arm's swing is compared with its own leg's over about a stride ...
    "same_side_corr": 0.3,        # ... and moving with it (correlation over this) for longer than that is robotic
    "swing_min_m": 0.03,          # both must swing at least this far forward and back to be judged
    "angle_pop_deg": 30.0,        # |fourth difference| of a knee or elbow angle: a one-frame spike of 5°, a 10° step
    "position_pop_m": 0.06,       # |fourth difference| of a joint's position: a one-frame spike of 1 cm, a 2 cm step
    "flip_m": 0.01,               # a knee this far behind the hip-ankle line (and bent) is flipped
    "flip_bend_deg": 170.0,       # straighter than this, a knee can't meaningfully bend either way
    "inside_mm": 20.0,            # a wrist this far under a body part's surface is inside it ...
    "fingertip_inside_mm": 35.0,  # ... and a fingertip this far (one resting on the body presses into it a little)
    "inside_frames": 2,           # ... for at least this many frames in a row (one frame is a graze)
    "inside_gap": 6,              # frames: two spells inside closer than this are one
    "inside_high_mm": 30.0,       # deeper than this, it's plainly through the body
    "stiff_window_s": 0.5,        # a joint's range is measured over this much time around each frame ...
    "stiff_s": 0.75,              # ... and one that stays under its limit this long (so frozen for ~1.25 s) is stiff
    "moving_speed": 0.25,         # m/s of the hips over the window: the body is travelling ...
    "turning_speed": 30.0,        # ... or °/s of the hips' turn: the body is turning
    "stiff_deg": {"knee": 3.0, "elbow": 2.0, "arm": 4.0, "leg": 4.0, "spine": 1.5, "head": 3.0},
}

HAND_POINTS = ("wrist", "thumb", "index", "pinky")
PART_WORD = {"torso": "the torso", "L thigh": "the left thigh", "R thigh": "the right thigh"}


def _arr(v) -> np.ndarray:
    a = np.asarray(v, dtype=float)
    return a.reshape(-1, 3)


def _runs(mask) -> list[list[int]]:
    out, start = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append([start, i - 1])
            start = None
    return out


def _angle(a, b, c) -> np.ndarray:
    """The angle at b (degrees), per frame."""
    u, v = a - b, c - b
    nu, nv = np.linalg.norm(u, axis=1), np.linalg.norm(v, axis=1)
    cos = np.einsum("ij,ij->i", u, v) / np.maximum(nu * nv, 1e-9)
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def _spikes(x: np.ndarray, limit: float) -> list[tuple[int, float]]:
    """Frames (clip indices) where a series jumps off its own path: the fourth difference (a one-frame spike of h gives
    6h, a step of h gives 3h; smooth motion, even fast, gives little) over the limit, at its local peak. With the
    size of the jump: how far that frame is from the midpoint of its neighbours."""
    x = x.reshape(len(x), -1)
    if len(x) < 5:
        return []
    d4 = np.diff(x, 4, axis=0)
    score = np.linalg.norm(d4, axis=1)
    out = []
    for i in range(len(score)):
        if score[i] > limit and score[i] >= (score[i - 1] if i else 0) and score[i] > (score[i + 1] if i + 1 < len(score) else 0):
            f = i + 2                              # d4[i] is centred on frame i + 2
            off = float(np.linalg.norm(x[f] - (x[f - 1] + x[f + 1]) / 2))
            out.append((f, off))
    return out


def contacts(point: np.ndarray, fps: float, o: dict) -> list[list[int]]:
    """Runs of frames (clip indices, inclusive) where a foot point is planted: down at its lowest, and not just landing
    or lifting off (the run's ends are trimmed while the point moves faster than contact_speed, or than half again
    the run's own median speed). The middle of a run is kept whatever its speed, so a foot that skates while it's
    down is a slide, not a step."""
    n = len(point)
    if n < 2:
        return []
    floor = float(np.percentile(point[:, 2], 5))
    d = np.linalg.norm(np.diff(point[:, :2], axis=0), axis=1) * fps
    speed = np.maximum(np.r_[d[0], d], np.r_[d, d[-1]])    # moving into or out of the frame
    out = []
    for a, b in _runs(point[:, 2] < floor + o["contact_height"]):
        # landing and lifting off are faster than the plant itself; a foot that skates all along keeps its run
        lim = max(o["contact_speed"], 1.5 * float(np.median(speed[a:b + 1])))
        while a <= b and speed[a] > lim:
            a += 1
        while b >= a and speed[b] > lim:
            b -= 1
        if b - a + 1 >= o["min_contact"]:
            out.append([a, b])
    return out


def _inside(p: np.ndarray, J: dict, part: dict) -> np.ndarray:
    """Per frame, how far point p is from a body part's axis as a share of its surface there (below 1: inside it).
    A part is a capsule between two joints with an elliptical cross-section: half_width along ``across`` (from its
    first joint to its second, e.g. the right hip to the left) and half_depth across that, centred ``center`` (those
    two directions, m) off the line between the joints; round without ``across``. Outside the span between its
    joints (or ``span``, the shares of the way from the first to the second it covers) a part doesn't count: the head,
    the hands and the feet aren't parts, and a thigh's ends are the hip and the knee."""
    a, b = J[part["from"]][:len(p)], J[part["to"]][:len(p)]
    axis = b - a
    length = np.maximum(np.linalg.norm(axis, axis=1), 1e-9)
    u = axis / length[:, None]
    t = np.einsum("ij,ij->i", p - a, u) / length
    d = p - (a + u * (t * length)[:, None])
    hw = float(part["half_width"])
    hd = float(part.get("half_depth") or hw)
    across = part.get("across")
    cx, cy = part.get("center") or (0.0, 0.0)
    if across and across[0] in J and across[1] in J:
        x = J[across[1]][:len(p)] - J[across[0]][:len(p)]
        x = x - u * np.einsum("ij,ij->i", x, u)[:, None]
        x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
        y = np.cross(u, x)
        e = np.sqrt(((np.einsum("ij,ij->i", d, x) - cx) / hw) ** 2 + ((np.einsum("ij,ij->i", d, y) - cy) / hd) ** 2)
    else:
        e = np.linalg.norm(d, axis=1) / hw
    lo, hi = part.get("span") or (0.0, 1.0)
    e[(t < lo) | (t > hi)] = np.inf
    return e


STIFF_WORD = {"knee": lambda s: f"{SIDE_WORD[s]} knee doesn't bend", "elbow": lambda s: f"{SIDE_WORD[s]} elbow stays locked",
              "arm": lambda s: f"{SIDE_WORD[s]} arm doesn't swing", "leg": lambda s: f"{SIDE_WORD[s]} leg doesn't swing",
              "spine": lambda s: "the spine is locked (no bend or twist)",
              "head": lambda s: "the head is locked to the body (it doesn't lead or follow the turn)"}


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _yaw(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The heading (degrees, counter-clockwise about Z, unwrapped) of the line from a to b on the ground."""
    d = b - a
    return np.degrees(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))


def _window_range(x: np.ndarray, h: int) -> np.ndarray:
    """max - min of x over [i - h, i + h] (clipped at the ends), per frame."""
    n = len(x)
    return np.array([np.ptp(x[max(0, i - h):min(n, i + h + 1)]) for i in range(n)])


def _stiff(J: dict, head_yaw, fps: float, o: dict) -> list[dict] | None:
    """Joints that barely move for a while as the body travels or turns, or None when there is too little to judge
    (no hips, or hips without the hip joints to give the body's heading)."""
    hips, lh, rh = J.get("hips"), J.get("L hip"), J.get("R hip")
    if hips is None or lh is None or rh is None:
        return None
    n = len(hips)
    h = max(1, int(round(o["stiff_window_s"] * fps / 2)))
    yaw = _yaw(rh, lh)                                          # the hips' heading
    idx = np.arange(n)
    lo, hi = np.maximum(0, idx - h), np.minimum(n - 1, idx + h)
    dt = np.maximum(hi - lo, 1) / fps
    travel = np.linalg.norm(hips[hi, :2] - hips[lo, :2], axis=1) / dt
    turn = np.abs(yaw[hi] - yaw[lo]) / dt
    walking, turning = travel > o["moving_speed"], turn > o["turning_speed"]
    moving = walking | turning
    if not moving.any():
        return []
    # the body's own frame per frame: up the spine, across the hips, and forward
    top = J.get("neck") if J.get("neck") is not None else J.get("chest")
    up = _unit(top - hips) if top is not None else np.tile([0.0, 0.0, 1.0], (n, 1))
    side = rh - lh
    side = _unit(side - up * np.einsum("ij,ij->i", side, up)[:, None])
    fwd = np.cross(up, side)

    # the arms hang from the shoulders: their swing is judged in the chest's frame (up the neck, across the shoulders),
    # so an arm held against a chest that twists as it walks still reads as not swinging
    chest, neck, ls, rs = J.get("chest"), J.get("neck"), J.get("L shoulder"), J.get("R shoulder")
    if chest is not None and neck is not None and ls is not None and rs is not None:
        cup = _unit(neck - chest)
        cside = rs - ls
        cside = _unit(cside - cup * np.einsum("ij,ij->i", cside, cup)[:, None])
        arm_frame = (cup, np.cross(cup, cside))
    else:
        arm_frame = (up, fwd)

    def swing(a, b, frame=(up, fwd)):                           # a limb's forward/back angle in the body's frame
        d = b - a
        u, f = frame
        return np.degrees(np.arctan2(np.einsum("ij,ij->i", d, f), -np.einsum("ij,ij->i", d, u)))

    series = []                                                 # (what, side, joint, degrees per frame, when it's judged)
    for s in SIDES:
        g = lambda k: J.get(f"{s} {k}")
        if g("hip") is not None and g("knee") is not None and g("ankle") is not None:
            series.append(("knee", s, f"{s} knee", _angle(g("hip"), g("knee"), g("ankle")), walking))
            series.append(("leg", s, f"{s} hip", swing(g("hip"), g("knee")), walking))
        if g("shoulder") is not None and g("elbow") is not None and g("wrist") is not None:
            series.append(("elbow", s, f"{s} elbow", _angle(g("shoulder"), g("elbow"), g("wrist")), walking))
            series.append(("arm", s, f"{s} shoulder", swing(g("shoulder"), g("wrist"), arm_frame), walking))
    if chest is not None and neck is not None:
        bend = _angle(hips, chest, neck)
        twist = (_yaw(rs, ls) - yaw) if ls is not None and rs is not None else np.zeros(n)
        # locked when neither the bend nor the twist moves: the larger of the two ranges is what's judged
        series.append(("spine", "", "spine", np.stack([bend, twist]), moving))
    if head_yaw is not None and len(head_yaw) >= n:
        series.append(("head", "", "head", np.asarray(head_yaw, float)[:n] - yaw, turning))
    out = []
    need = max(2, int(round(o["stiff_s"] * fps)))
    for what, s, joint, x, judged in series:
        rng = np.max(np.stack([_window_range(r, h) for r in x]), axis=0) if x.ndim == 2 else _window_range(x, h)
        for a, b in _runs(judged & (rng < o["stiff_deg"][what])):
            if b - a + 1 < need:
                continue
            a2, b2 = max(0, a - h), min(n - 1, b + h)                       # the frozen stretch the windows cover
            r = rng[a:b + 1].max()
            out.append({"what": what, "side": s, "joint": joint, "frames": [int(a2), int(b2)], "range_deg": round(float(r), 1),
                        "while": "turns" if turning[a:b + 1].mean() > walking[a:b + 1].mean() else "travels",
                        "seconds": round((b2 - a2 + 1) / fps, 1)})
    # a whole limb frozen reads as one thing: the arm (or leg) that doesn't swing, not its elbow (or knee) as well
    whole = {("elbow", "arm"), ("knee", "leg")}
    return [x for x in out if not any((x["what"], y["what"]) in whole and x["side"] == y["side"]
                                      and x["frames"][0] <= y["frames"][1] and y["frames"][0] <= x["frames"][1] for y in out)]


def slaps(point: np.ndarray, fps: float, o: dict) -> list[dict]:
    """Landings of a foot point (the ball) that don't slow down: the point is still dropping at ``slap_speed`` or
    more into the frame it stops on the floor (its touchdown), and at ``slap_share`` or more of its fastest drop over
    the frames before, so the forefoot slaps flat instead of being lowered. [{"index" (the landing frame), "mm" (its last
    frame's drop), "peak_mm"}]."""
    if len(point) < 4:
        return []
    z = point[:, 2]
    floor = float(np.percentile(z, 5))
    out = []
    for a, b in _runs(z < floor + o["contact_height"]):
        if b - a + 1 < o["min_contact"]:
            continue
        while a < b and z[a] - z[a + 1] > 0.001:                      # touchdown: where it stops dropping
            a += 1
        if a < 2:
            continue
        drops = z[max(0, a - 4):a] - z[max(1, a - 3):a + 1]             # how far it fell into each frame, up to a
        last, peak = float(drops[-1]), float(drops.max())
        if last * fps >= o["slap_speed"] and last >= o["slap_share"] * peak:
            out.append({"index": a, "mm": round(last * 1000, 1), "peak_mm": round(peak * 1000, 1)})
    return out


def drags(point: np.ndarray, planted: np.ndarray, fps: float, o: dict) -> list[list[int]]:
    """Runs of frames (clip indices, inclusive) where a foot point skims the floor while it swings: within ``drag_m``
    of its floor, moving faster than ``drag_speed`` along the ground, outside the foot's plants and the two frames
    (at 24 fps) either side of them (a planted point that moves is a slide; next to a plant it's landing or lifting
    off), for ``drag_frames`` or more."""
    if len(point) < 2:
        return []
    near = max(1, int(round(2 * fps / 24)))
    planted = np.array([planted[max(0, i - near):i + near + 1].any() for i in range(len(planted))])
    z = point[:, 2] - float(np.percentile(point[:, 2], 5))
    d = np.linalg.norm(np.diff(point[:, :2], axis=0), axis=1) * fps
    speed = np.minimum(np.r_[d[0], d], np.r_[d, d[-1]])       # moving into and out of the frame
    low = (z < o["drag_m"]) & (speed > o["drag_speed"]) & ~planted
    return [[a, b] for a, b in _runs(low) if b - a + 1 >= o["drag_frames"]]


def arm_with_leg(J: dict, fps: float, o: dict) -> list[dict] | None:
    """While the body travels, an arm whose forward swing (wrist against shoulder, along the travel) moves with its
    own side's leg (ankle against hip) rather than against it, for longer than about a stride: [{"side", "frames"
    (clip indices), "corr"}], or None when it can't be measured."""
    need = ["hips"] + [f"{s} {j}" for s in SIDES for j in ("shoulder", "wrist", "hip", "ankle")]
    if not all(k in J for k in need):
        return None
    n = len(J["hips"])
    w = max(4, int(round(o["swing_window_s"] * fps)))
    if n < w + 2:
        return None
    h = J["hips"][:, :2]
    out = []
    for s in SIDES:
        arm_v, leg_v = J[f"{s} wrist"] - J[f"{s} shoulder"], J[f"{s} ankle"] - J[f"{s} hip"]
        bad = np.zeros(n, bool)
        corr_at = np.zeros(n)
        for c in range(n):
            a, b = max(0, c - w // 2), min(n, c + w // 2 + 1)
            d = h[b - 1] - h[a]
            if np.linalg.norm(d) / max((b - 1 - a) / fps, 1e-9) < o["moving_speed"]:
                continue                                  # not travelling: not judged
            fwd = d / np.linalg.norm(d)
            arm, leg = arm_v[a:b, :2] @ fwd, leg_v[a:b, :2] @ fwd
            if np.ptp(arm) < o["swing_min_m"] or np.ptp(leg) < o["swing_min_m"]:
                continue                                  # an arm that doesn't swing is a stiff joint, not this
            r = float(np.corrcoef(arm, leg)[0, 1])
            corr_at[c] = r
            bad[c] = r > o["same_side_corr"]
        for a, b in _runs(bad):
            if b - a + 1 >= w:
                out.append({"side": s, "frames": [a, b], "corr": round(float(corr_at[a:b + 1].mean()), 2)})
    return out


def _slide(point: np.ndarray, run: list[int]) -> tuple[float, int]:
    """The furthest a planted point gets from where it was planted (m, along the ground) and the frame (index)."""
    seg = point[run[0]:run[1] + 1, :2]
    d = np.linalg.norm(seg - seg[0], axis=1)
    k = int(np.argmax(d))
    return float(d[k]), run[0] + k


def check(samples: dict, **options) -> dict:
    o = dict(DEFAULTS, **options)
    fps = float(samples.get("fps") or 24.0)
    first = int(samples.get("first", 1))
    J = {k: _arr(v) for k, v in (samples.get("joints") or {}).items()}
    n = min((len(v) for v in J.values()), default=0)
    J = {k: v[:n] for k, v in J.items()}
    frame = lambda i: first + int(i)
    res = {"fps": fps, "frames": [first, first + n - 1] if n else [first, first - 1], "feet": {}, "joints": {},
           "ik_flips": [], "pops": [], "hips": None, "issues": []}
    if n < 3:
        res["skipped"] = "fewer than 3 frames to measure"
        res["ok"], res["summary"] = True, summary(res)
        return res
    issues = res["issues"]

    # --- feet: contacts and slide, the heel (ankle) and the ball (toe) separately, so a roll isn't a slide ---
    for s in SIDES:
        foot = {"contacts": [], "planted_frames": 0, "max_slide_mm": 0.0, "slide_frame": None, "slides": []}
        planted = np.zeros(n, bool)
        for part, joint in (("heel", "ankle"), ("ball", "toe")):     # the sole's ground points, else the joints above
            p = J.get(f"{s} {part}")
            if p is None:
                p = J.get(f"{s} {joint}")
            if p is None:
                continue
            for r in contacts(p, fps, o):
                planted[r[0]:r[1] + 1] = True
                dist, k = _slide(p, r)
                mm = round(dist * 1000, 1)
                if mm > foot["max_slide_mm"]:
                    foot["max_slide_mm"], foot["slide_frame"] = mm, frame(k)
                if mm > o["slide_warn_mm"]:
                    foot["slides"].append({"part": part, "frames": [frame(r[0]), frame(r[1])], "mm": mm, "frame": frame(k)})
        if not any(f"{s} {p}" in J for p in ("heel", "ball", "ankle", "toe")):
            continue
        runs = _runs(planted)
        foot["contacts"] = [[frame(a), frame(b)] for a, b in runs]
        foot["planted_frames"] = int(planted.sum())
        res["feet"][s] = foot
        worst = {}                                  # one issue per plant: the heel's or the ball's slide, whichever is more
        for sl in foot["slides"]:
            k = next(i for i, (a, b) in enumerate(runs) if frame(a) <= sl["frames"][0] <= frame(b))
            if k not in worst or sl["mm"] > worst[k]["mm"]:
                worst[k] = sl
        ball = J.get(f"{s} ball", J.get(f"{s} toe"))
        if ball is not None:
            foot["drags"] = [[frame(a), frame(b)] for a, b in drags(ball, planted, fps, o)]
            for a, b in foot["drags"][:3]:
                issues.append({"kind": "toe_drag", "joint": f"{s} foot", "frame": a, "frames": [a, b], "value": b - a + 1,
                               "unit": "frames", "severity": "medium",
                               "text": f"{SIDE_WORD[s]} toe drags along the floor, frames {a}–{b} (it skims the floor as it swings)"})
            foot["slaps"] = []
            for sp in slaps(ball, fps, o):
                foot["slaps"].append(frame(sp["index"]))
                if len(foot["slaps"]) <= 3:
                    issues.append({"kind": "foot_slap", "joint": f"{s} foot", "frame": frame(sp["index"]), "value": sp["mm"],
                                   "unit": "mm", "severity": "low",
                                   "text": f"{SIDE_WORD[s]} foot slaps down at frame {frame(sp['index'])} (the forefoot drops "
                                           f"{sp['mm']:.0f} mm into its landing, not slowing)"})
        for sl in sorted(worst.values(), key=lambda x: -x["mm"])[:3]:
            issues.append({"kind": "foot_slide", "joint": f"{s} foot", "frame": sl["frame"], "value": sl["mm"], "unit": "mm",
                           "severity": "high" if sl["mm"] > o["slide_high_mm"] else "medium",
                           "text": f"{SIDE_WORD[s]} foot slides {sl['mm']:.0f} mm at frame {sl['frame']}"
                                   f" ({sl['part']}, planted frames {sl['frames'][0]}–{sl['frames'][1]})"})

    # --- knees and elbows: angle per frame, its biggest jump, and pops ---
    for s in SIDES:
        for limb, (a, b, c) in LIMBS.items():
            pa, pb, pc = (J.get(f"{s} {x}") for x in (a, b, c))
            if pa is None or pb is None or pc is None:
                continue
            ang = _angle(pa, pb, pc)
            vel = np.diff(ang)
            j = int(np.argmax(np.abs(vel)))
            pops = _spikes(ang, o["angle_pop_deg"])
            name = f"{s} {limb}"
            res["joints"][name] = {"min_deg": round(float(ang.min()), 1), "max_deg": round(float(ang.max()), 1),
                                   "max_jump_deg": round(float(abs(vel[j])), 1), "jump_frame": frame(j + 1),
                                   "pops": [frame(i) for i, _ in pops]}
            for i, off in pops[:3]:
                issues.append({"kind": "joint_pop", "joint": name, "frame": frame(i), "value": round(off, 1),
                               "unit": "deg", "severity": "medium",
                               "text": f"{SIDE_WORD[s]} {limb} pops at frame {frame(i)} "
                                       f"(the angle jumps {vel[i - 1]:+.0f}° then {vel[i]:+.0f}°)"})

    # --- IK flips: a knee behind the hip-ankle line, against the foot's forward direction ---
    for s in SIDES:
        hip, knee, ankle, toe = (J.get(f"{s} {x}") for x in ("hip", "knee", "ankle", "toe"))
        if hip is None or knee is None or ankle is None or toe is None:
            continue
        fwd = toe - ankle
        fwd[:, 2] = 0
        fwd /= np.maximum(np.linalg.norm(fwd, axis=1, keepdims=True), 1e-9)
        axis = ankle - hip
        axis /= np.maximum(np.linalg.norm(axis, axis=1, keepdims=True), 1e-9)
        rel = knee - hip
        off = rel - axis * np.einsum("ij,ij->i", rel, axis)[:, None]     # the knee's offset from the hip-ankle line
        ahead = np.einsum("ij,ij->i", off, fwd)
        bent = _angle(hip, knee, ankle) < o["flip_bend_deg"]
        for a, b in _runs((ahead < -o["flip_m"]) & bent):
            res["ik_flips"].append({"joint": f"{s} knee", "frames": [frame(a), frame(b)],
                                    "behind_mm": round(float(-ahead[a:b + 1].min()) * 1000, 1)})
            issues.append({"kind": "ik_flip", "joint": f"{s} knee", "frame": frame(a), "value": round(float(-ahead[a:b + 1].min()) * 1000, 1),
                           "unit": "mm", "severity": "high",
                           "text": f"{SIDE_WORD[s]} knee bends backwards"
                                   + (f" at frame {frame(a)}" if a == b else f" over frames {frame(a)}–{frame(b)}")})

    # --- position pops: the hips, hands and feet jumping between frames ---
    for name in ("hips", "L wrist", "R wrist", "L ankle", "R ankle"):
        p = J.get(name)
        if p is None:
            continue
        for i, off in _spikes(p, o["position_pop_m"])[:3]:
            mm = round(off * 1000, 1)
            res["pops"].append({"joint": name, "frame": frame(i), "mm": mm})
            label = name if name == "hips" else f"{SIDE_WORD[name[0]]} {'hand' if 'wrist' in name else 'foot'}"
            issues.append({"kind": "position_pop", "joint": name, "frame": frame(i), "value": mm, "unit": "mm",
                           "severity": "medium", "text": f"{label} jumps at frame {frame(i)} ({mm:.0f} mm off its path)"})

    # --- hands inside the body: a wrist or fingertip inside the torso or a thigh for more than a frame ---
    body = [b for b in samples.get("body") or [] if b.get("from") in J and b.get("to") in J]
    if body:
        res["hands_in_body"] = []
        for s in SIDES:
            pts = [(k, J[f"{s} {k}"]) for k in HAND_POINTS if f"{s} {k}" in J]
            if not pts:
                continue
            by_part = {}
            for part in body:
                # how deep under the surface (m), roughly: the share of the way in, times the part's smaller radius;
                # a fingertip counts from deeper than the wrist (as a share of its own limit, so they compare)
                r = min(float(part["half_width"]), float(part.get("half_depth") or part["half_width"]))
                lim = {k: o["inside_mm"] if k == "wrist" else o["fingertip_inside_mm"] for k, _ in pts}
                depth = np.array([(1 - _inside(p, J, part)) * r * 1000 for _, p in pts])          # mm, per point
                share = np.max(depth / np.array([lim[k] for k, _ in pts])[:, None], axis=0)
                name = part.get("part", "body")
                old = by_part.get(name)
                by_part[name] = (share, depth.max(axis=0)) if old is None else \
                    (np.maximum(old[0], share), np.maximum(old[1], depth.max(axis=0)))           # (the torso is two)
            for name, (share, depth) in by_part.items():
                spells = []
                for a, b in _runs(share >= 1.0):
                    if spells and a - spells[-1][1] - 1 < o["inside_gap"]:
                        spells[-1][1] = b
                    else:
                        spells.append([a, b])
                for a, b in spells:
                    if b - a + 1 < o["inside_frames"]:
                        continue
                    mm = round(float(depth[a:b + 1].max()), 1)
                    hit = {"hand": s, "part": name, "frames": [frame(a), frame(b)], "depth_mm": mm}
                    res["hands_in_body"].append(hit)
                    issues.append({"kind": "hand_in_body", "joint": f"{s} wrist", "frame": frame(a), "frames": hit["frames"],
                                   "value": mm, "unit": "mm", "severity": "high" if mm > o["inside_high_mm"] else "medium",
                                   "text": f"{SIDE_WORD[s]} hand inside {PART_WORD.get(name, name)}, "
                                           f"frames {frame(a)}–{frame(b)} (up to {mm:.0f} mm deep)"})

    # --- eyes: a dead stare (no blinks) or eyes fixed while the head turns ---
    face = samples.get("face") or {}
    if face:
        from .eyes import find_blinks, stare_check
        lids = (np.asarray(face.get("eyeBlinkLeft") or [0.0] * n, float)[:n] + np.asarray(face.get("eyeBlinkRight") or [0.0] * n, float)[:n]) / 2
        found = stare_check({k: list(v)[:n] for k, v in face.items()}, samples.get("head_yaw"), fps)
        res["eyes"] = {"blinks": len(find_blinks(lids, {"blink_peak": 0.8})), "seconds": round(n / fps, 1),
                       "closes_fully": bool(lids.max() >= 0.98) if len(lids) else False}
        for i in found:
            i["frame"] = frame(i["frame"])
            i["frames"] = [frame(x) for x in i["frames"]]
            i["text"] += f" (frames {i['frames'][0]}–{i['frames'][1]})"
            issues.append(i)

    # --- the mouth against the voice: shut on a loud sound, open in silence (with "mouth" and "voice") ---
    jaw = (samples.get("mouth") or {}).get("jawOpen")
    voice = samples.get("voice")
    if jaw and voice:
        from . import lipcheck
        start = int(voice.get("start", first))                      # the file's frame at the voice's t=0
        db = lipcheck.per_frame(voice, fps, n, offset=start - first)
        lr = lipcheck.check(db, list(jaw)[:n], fps, first=first)
        res["mouth"] = {"from": voice.get("from", "audio"), "ok": lr["ok"], "loud_frames": lr["loud_frames"],
                        "skipped": lr.get("skipped"), "summary": lipcheck.summary(lr)}
        issues.extend(lr["issues"])

    # --- stiff joints: frozen while the body travels or turns ---
    stiff = _stiff(J, samples.get("head_yaw"), fps, o)
    if stiff is not None:
        res["stiff"] = []
        for st in stiff:
            st["frames"] = [frame(st["frames"][0]), frame(st["frames"][1])]
            res["stiff"].append(st)
            issues.append({"kind": "stiff_joint", "joint": st["joint"], "frame": st["frames"][0], "frames": st["frames"],
                           "value": st["range_deg"], "unit": "deg", "severity": "low" if st["joint"] in ("spine", "head") else "medium",
                           "text": f"{STIFF_WORD[st['what']](st['side'])}, frames {st['frames'][0]}–{st['frames'][1]} "
                                   f"(moves {st['range_deg']:.1f}° while the body {st['while']})"})

    # --- an arm swinging with its own leg (robotic: a walk's arms swing against their own side's legs) ---
    same = arm_with_leg(J, fps, o)
    if same is not None:
        res["arm_with_leg"] = []
        for x in same:
            fr = [frame(x["frames"][0]), frame(x["frames"][1])]
            res["arm_with_leg"].append({"side": x["side"], "frames": fr, "corr": x["corr"]})
            issues.append({"kind": "arm_with_leg", "joint": f"{x['side']} shoulder", "frame": fr[0], "frames": fr,
                           "value": x["corr"], "unit": "corr", "severity": "medium",
                           "text": f"{SIDE_WORD[x['side']]} arm swings with the {SIDE_WORD[x['side']]} leg, frames {fr[0]}–{fr[1]} "
                                   f"(a walk's arms swing against their own side's legs)"})

    # --- hips travel ---
    h = J.get("hips")
    if h is not None:
        steps = np.linalg.norm(np.diff(h[:, :2], axis=0), axis=1)
        secs = (n - 1) / fps
        res["hips"] = {"path_m": round(float(steps.sum()), 3), "net_m": round(float(np.linalg.norm(h[-1, :2] - h[0, :2])), 3),
                       "speed_m_s": round(float(steps.sum() / secs), 3) if secs else 0.0,
                       "bob_cm": round(float(h[:, 2].max() - h[:, 2].min()) * 100, 1)}

    order = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda x: (order[x["severity"]], x["frame"]))
    res["ok"] = not issues
    res["summary"] = summary(res)
    return res


def summary(res: dict) -> str:
    if res.get("skipped"):
        return f"Motion check skipped: {res['skipped']}."
    if not res["issues"]:
        slide = max((f["max_slide_mm"] for f in res["feet"].values()), default=0.0)
        bits = [f"planted feet move at most {slide:.0f} mm"] if res["feet"] else []
        hands = ", hands clear of the body" if res.get("hands_in_body") is not None else ""
        hands += ", no stiff joints" if res.get("stiff") is not None else ""
        return "No foot slide, pops or flipped knees" + hands + (f" ({', '.join(bits)})" if bits else "") + "."
    kinds = {}
    for i in res["issues"]:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    words = {"foot_slide": "foot slide", "joint_pop": "joint pop", "ik_flip": "flipped knee", "position_pop": "position pop",
             "dead_stare": "dead stare", "fixed_eyes": "fixed gaze", "hand_in_body": "hand inside the body",
             "stiff_joint": "stiff joint", "foot_slap": "foot slap", "toe_drag": "toe drag", "arm_with_leg": "arm swinging with its leg", "mouth_shut_loud": "mouth shut on a loud sound",
             "mouth_open_silent": "mouth open in silence"}
    parts = [f"{c} {words[k]}{'s' if c > 1 else ''}" for k, c in kinds.items()]
    return f"{', '.join(parts)}: {res['issues'][0]['text']}."


def compact(res: dict, limit: int = 8) -> dict:
    """The parts worth storing with a review or a change card (contacts and per-joint numbers, the top issues)."""
    keep = {k: res.get(k) for k in ("fps", "frames", "feet", "joints", "ik_flips", "hips", "eyes", "mouth", "hands_in_body", "stiff",
                                    "arm_with_leg", "ok", "summary", "skipped")}
    keep["issues"] = res.get("issues", [])[:limit]
    keep["issue_count"] = len(res.get("issues", []))
    kinds: dict[str, int] = {}
    for i in res.get("issues", []):
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    keep["issue_kinds"] = kinds                  # all of them by kind, though only the top issues are kept
    return keep


def as_text(res: dict | None, label: str = "the motion") -> str:
    """The check in plain words for a reader that can't see the numbers (the AI reviewer): what was measured, the
    issues with their frames, and the clean numbers too, so "no issues" reads as measured rather than missing."""
    if not res:
        return f"{label}: not measured."
    if res.get("skipped"):
        return f"{label}: not measured ({res['skipped']})."
    fr = res.get("frames") or []
    head = f"{label}, frames {fr[0]}–{fr[1]}" if len(fr) == 2 and fr[1] >= fr[0] else label
    lines = [f"{head}: {res.get('summary') or summary(res)}"]
    issues = res.get("issues") or []
    for i in issues:
        lines.append(f"- [{i.get('severity', 'medium')}] {i['text']}")
    more = int(res.get("issue_count") or len(issues)) - len(issues)
    if more > 0:
        lines.append(f"- and {more} more of the same kinds")
    feet = res.get("feet") or {}
    if feet:
        lines.append("- planted feet: " + "; ".join(
            f"{SIDE_WORD.get(s, s)} {len(f.get('contacts') or [])} plants, moving at most {float(f.get('max_slide_mm') or 0):.0f} mm"
            for s, f in sorted(feet.items())))
    joints = res.get("joints") or {}
    if joints:
        lines.append("- knee and elbow range: " + "; ".join(
            f"{SIDE_WORD.get(k.split()[0], k.split()[0])} {k.split()[1]} {j['min_deg']:.0f}–{j['max_deg']:.0f}°"
            for k, j in sorted(joints.items())))
    h = res.get("hips")
    if h:
        lines.append(f"- hips: travel {h['path_m']:.2f} m at {h['speed_m_s']:.2f} m/s, bob {h['bob_cm']:.1f} cm")
    e = res.get("eyes")
    if e:
        lines.append(f"- eyes: {e['blinks']} blinks in {e['seconds']} s" + ("" if e.get("closes_fully") else ", lids never close fully"))
    mo = res.get("mouth")
    if mo:
        lines.append(f"- mouth against the voice ({'its words' if mo.get('from') == 'words' else 'its audio'}): {mo['summary']}")
    if res.get("hands_in_body") is not None and not res["hands_in_body"]:
        lines.append("- hands: clear of the torso and thighs")
    return "\n".join(lines)


def angle_between(a, b, c) -> float:
    """The angle at b in degrees (for tests and callers with single points)."""
    return float(_angle(_arr(a), _arr(b), _arr(c))[0])

