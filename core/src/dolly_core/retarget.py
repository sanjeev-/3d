"""Body capture onto the rig: MediaPipe landmarks (capture.json) -> per-frame values for the rig's animation controls.

    plan = retarget(capture, rig_skeleton(), fps=24)

The capture (marionette/mocap.py) gives, per video frame, MediaPipe's 33 ``world_pose`` landmarks in hip-relative
metres (x right, y down, z away from the camera) with a visibility score. The result drives the same controls the base
models' walk keys (``keyed_by_walk`` in rigs/zen_base.json): ``C Hips 1`` location and rotation, ``C Spine 2/3``,
``C Neck 1`` and ``C Head 1`` rotations, and the four IK targets and poles. It is in the rig's armature space and in
the rig's proportions: each limb keeps the performer's directions, never their lengths.

Steps: landmarks below the visibility threshold are filled from neighbouring frames; a limb (or the head) the capture
never sees isn't keyed at all, and without both legs the hips' location isn't either (it comes from the feet), so the
file keeps its own pose there (a seated, waist-up take drives only the upper body);
the motion is resampled to the shot's frame rate (along a curve, so a fast swing doesn't kink) and smoothed (heavily
where it is slow, lightly where it is fast, so accents survive); feet that are flat on the ground and moving with the
body are found, and each stays locked where it landed until it lifts, easing out of the lock towards where the free
foot is going (no pop at lift-off); the root moves by what the planted feet push (the capture itself has no travel);
the hips drop where a leg would otherwise overreach, softly, so a leg never snaps straight; a hand that the rig's
proportions would put inside its torso or a thigh (a performer with a slimmer body resting a hand on the belly) is
pushed out to just above the surface, eased in and out. Nothing is invented: what isn't in the capture stays at the
rig's rest pose.

The filmmaker can tune the transfer before anything is keyed (``tuning``: trim, smoothing strength, foot locking,
keeping the hands off the body);
the plan records the settings and carries a stick-figure preview (``preview``: points per frame) to check it by.

``synthetic_capture`` builds a capture from known motion on this skeleton (forward kinematics), for tests and for
checking the Blender side.
"""
from __future__ import annotations

import json
import math
from importlib import resources

import numpy as np

HIPS, SPINE1, SPINE2, SPINE3, NECK, HEAD = "C Hips 1", "C Spine 1", "C Spine 2", "C Spine 3", "C Neck 1", "C Head 1"
SIDES = ("L", "R")


def foot_target(s):
    return f"cont_ik_fk_{s} Thigh 1.003"


def leg_pole(s):
    return f"cont_ik_fk_{s} Thigh 1.004"


def hand_target(s):
    return f"cont_ik_fk_{s} UpperArm 1.003"


def arm_pole(s):
    return f"cont_ik_fk_{s} UpperArm 1.004"


CONTROLS = [HIPS, SPINE2, SPINE3, NECK, HEAD] + [f(s) for s in SIDES for f in (foot_target, leg_pole, hand_target, arm_pole)]
# rest geometry the retarget measures (bone heads/tails), besides the controls and their parents
_GEOMETRY = [SPINE1] + [f"{s} {b}" for s in SIDES for b in ("Thigh 1", "Calf 1", "Foot 1", "Toe 1", "Foot End", "Shoulder 1",
                                                             "UpperArm 1", "Forearm 1", "Hand 1", "FingerB 1", "FingerE 1")]

# MediaPipe pose landmarks
LANDMARKS = ["nose", "left_eye_inner", "left_eye", "left_eye_outer", "right_eye_inner", "right_eye", "right_eye_outer",
             "left_ear", "right_ear", "mouth_left", "mouth_right", "left_shoulder", "right_shoulder", "left_elbow",
             "right_elbow", "left_wrist", "right_wrist", "left_pinky", "right_pinky", "left_index", "right_index",
             "left_thumb", "right_thumb", "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle",
             "left_heel", "right_heel", "left_foot_index", "right_foot_index"]
LM = {n: i for i, n in enumerate(LANDMARKS)}
_SIDE = {"L": "left", "R": "right"}

# MediaPipe world axes (x right, y down, z away from the camera) -> the rig's armature axes (X to the character's left,
# Y backwards, Z up). A performer facing the camera faces the rig's front (-Y).
_MP_TO_RIG = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])

# Head points relative to the head bone's head (the top of the neck), rest pose, armature space: the body skeleton has
# no face bones, so the head's turn is measured from where ears, eyes and nose sit on an average head.
_HEAD_POINTS = {"nose": (0, -0.105, 0.06), "left_ear": (0.075, 0.01, 0.075), "right_ear": (-0.075, 0.01, 0.075),
                "left_eye": (0.032, -0.085, 0.085), "right_eye": (-0.032, -0.085, 0.085),
                "left_eye_inner": (0.015, -0.09, 0.085), "right_eye_inner": (-0.015, -0.09, 0.085),
                "left_eye_outer": (0.048, -0.075, 0.085), "right_eye_outer": (-0.048, -0.075, 0.085),
                "mouth_left": (0.022, -0.095, 0.02), "right_mouth": (-0.022, -0.095, 0.02)}
_HEAD_POINTS["mouth_right"] = _HEAD_POINTS.pop("right_mouth")

DEFAULTS = {
    "visibility": 0.5,          # landmarks below this are treated as missing and filled
    "smooth_slow": 2.0,         # smoothing (gaussian sigma, frames at 24 fps) where the motion is slow ...
    "smooth_fast": 0.5,         # ... and where it is fast (accents and contacts stay sharp)
    "fast_speed": 1.5,          # m/s at which smoothing is lightest
    "contact_enter": 0.015,     # m: a foot this close to the lowest foot, and flat, is planted ...
    "contact_exit": 0.025,      # ... until it rises above this
    "contact_speed": 0.35,      # m/s: and it isn't moving up or down faster than this
    "contact_slip": 0.25,       # m/s: nor along the ground, against the body, faster than this (lifting off, landing)
    "min_contact": 3,           # frames
    "flat": 0.004,              # m: a foot whose ball is less than this above its heel (from the rest pose) is flat
    "blend": 3,                 # frames to ease into and out of a lock
    "reach": 0.995,             # a limb never stretches past this share of its length ...
    "reach_soft": 0.975,        # ... and a leg past this share straightens ever more slowly towards it
    "hand_clearance": 0.02,     # m: a wrist is kept this far above the body's surface (the hand's own thickness) ...
    "knuckle_clearance": 0.01,  # ... and the knuckles this far
    "hand_band": 0.03,          # m: a hand coming within this of the clearance slows into it (no stopping dead)
    "toe_low": 0.006,           # m: a swinging foot's ball or heel that would pass lower than this above its floor ...
    "toe_speed": 0.4,           # ... while moving faster than this (m/s) along the ground, for two frames or more
                                #     (motioncheck's toe drag) ...
    "toe_clearance": 0.012,     # ... is lifted to this
}

# the body as capsules for keeping the hands out of it, from the skeleton (the Blender sampler measures them from the
# mesh, motion_check.py; a plan can be given those): (part, from, to, across, half-width and half-depth as shares of
# a measure of the skeleton)
BODY_FROM_SKELETON = [("torso", "hips", "chest", ("R hip", "L hip"), "hip_half", 1.3, 1.05),
                      ("torso", "chest", "neck", ("R shoulder", "L shoulder"), "shoulder_half", 0.8, 0.7),
                      ("L thigh", "L hip", "L knee", None, "thigh", 0.22, 0.22),
                      ("R thigh", "R hip", "R knee", None, "thigh", 0.22, 0.22)]


# ---------- the rig ----------
def rig_skeleton(name: str = "zen") -> dict:
    """What the retarget needs from a rig export (rigs/<name>_base.json): the controls, the bones it measures and
    their parents, as {bone: {"parent", "matrix_local"}}."""
    data = json.loads(resources.files("dolly_core").joinpath(f"rigs/{name}_base.json").read_text())
    return skeleton_from_export(data)


def skeleton_from_export(data: dict) -> dict:
    bones = {b["name"]: b for b in data["bones"]}
    need, out = list(CONTROLS + _GEOMETRY), {}
    while need:
        n = need.pop()
        if n in out:
            continue
        if n not in bones:
            raise ValueError(f"the rig has no bone {n!r}")
        b = bones[n]
        out[n] = {"parent": b["parent"], "matrix_local": b["matrix_local"], "head": b["head"], "tail": b["tail"]}
        if b["parent"]:
            need.append(b["parent"])
    return {"armature": data.get("armature", ""), "bones": out}


class _Rig:
    def __init__(self, sk: dict):
        self.bones = sk["bones"]
        self.rest = {n: np.array(b["matrix_local"], float) for n, b in self.bones.items()}
        self.head = {n: np.array(b["head"], float) for n, b in self.bones.items()}
        self.tail = {n: np.array(b["tail"], float) for n, b in self.bones.items()}
        h = self.head
        self.len = {}
        for s in SIDES:
            self.len[s, "thigh"] = np.linalg.norm(h[f"{s} Calf 1"] - h[f"{s} Thigh 1"])
            self.len[s, "shin"] = np.linalg.norm(h[f"{s} Foot 1"] - h[f"{s} Calf 1"])
            self.len[s, "upper"] = np.linalg.norm(h[f"{s} Forearm 1"] - h[f"{s} UpperArm 1"])
            self.len[s, "fore"] = np.linalg.norm(h[f"{s} Hand 1"] - h[f"{s} Forearm 1"])

    def rest_points(self) -> dict:
        """The rest pose as named landmark points (armature space)."""
        h, t = self.head, self.tail
        p = {}
        for s in SIDES:
            n = _SIDE[s]
            p[f"{n}_hip"], p[f"{n}_knee"], p[f"{n}_ankle"] = h[f"{s} Thigh 1"], h[f"{s} Calf 1"], h[f"{s} Foot 1"]
            p[f"{n}_heel"], p[f"{n}_foot_index"] = h[f"{s} Foot End"], h[f"{s} Toe 1"]
            p[f"{n}_shoulder"], p[f"{n}_elbow"], p[f"{n}_wrist"] = h[f"{s} UpperArm 1"], h[f"{s} Forearm 1"], h[f"{s} Hand 1"]
            p[f"{n}_index"], p[f"{n}_pinky"] = t[f"{s} FingerB 1"], t[f"{s} FingerE 1"]
            p[f"{n}_thumb"] = h[f"{s} Hand 1"] + 0.6 * (t[f"{s} FingerB 1"] - h[f"{s} Hand 1"]) + np.array([0, -0.03, -0.01])
        for k, v in _HEAD_POINTS.items():
            p[k] = h[HEAD] + np.array(v)
        return p

    def parent_rest_chain(self, name: str) -> np.ndarray:
        """parent's rest^-1 @ rest (identity-free relative rest transform)."""
        par = self.bones[name]["parent"]
        if not par:
            return self.rest[name]
        return np.linalg.inv(self.rest[par]) @ self.rest[name]


# ---------- small rotation helpers ----------
def _unit(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n < 1e-12, 1, n)


def _frame(x, up):
    """Right-handed basis (columns) with its X along x and its Z towards up."""
    x = _unit(x)
    z = _unit(up - np.dot(up, x) * x)
    return np.column_stack([x, np.cross(z, x), z])


def _from_frames(x, up, x0, up0):
    """The rotation that turns the rest frame (x0, up0) into (x, up)."""
    return _frame(x, up) @ _frame(x0, up0).T


def quat_from_matrix(m):
    m = np.asarray(m, float)[:3, :3]
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = [0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [(m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s]
    q = np.array(q)
    return q / np.linalg.norm(q)


def matrix_from_quat(q):
    w, x, y, z = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _slerp_m(a, b, t):
    qa, qb = quat_from_matrix(a), quat_from_matrix(b)
    if np.dot(qa, qb) < 0:
        qb = -qb
    d = min(1.0, float(np.dot(qa, qb)))
    th = math.acos(d)
    if th < 1e-6:
        q = qa
    else:
        q = (math.sin((1 - t) * th) * qa + math.sin(t * th) * qb) / math.sin(th)
    return matrix_from_quat(q)


def rot_axis(axis, angle):
    axis = _unit(np.asarray(axis, float))
    return matrix_from_quat([math.cos(angle / 2), *(math.sin(angle / 2) * axis)])


def _m4(r, t):
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = r, t
    return m


def _pt(m, p):
    return m[:3, :3] @ p + m[:3, 3]


# ---------- the capture ----------
def _load(capture: dict, threshold: float):
    frames = capture.get("frames") or []
    if not frames:
        raise ValueError("The capture has no frames.")
    times = np.array([float(f.get("time", i / float(capture.get("fps") or 30))) for i, f in enumerate(frames)])
    pts = np.zeros((len(frames), 33, 3))
    vis = np.zeros((len(frames), 33))
    for i, f in enumerate(frames):
        wp = f.get("world_pose") or []
        if len(wp) != 33:
            continue
        a = np.array([[p["x"], p["y"], p["z"]] for p in wp], float)
        pts[i] = a @ _MP_TO_RIG.T
        vis[i] = [min(float(p.get("visibility", 1)), float(p.get("presence", 1))) for p in wp]
    good = vis >= threshold
    if not good.any():
        raise ValueError("No frame of the capture has a visible body.")
    return times, pts, good


def _fill(times, pts, good, rest_rel):
    """Missing landmarks from neighbouring frames (linear, held at the ends); one never seen sits at the rig's rest
    pose (and what it drives isn't keyed)."""
    out = pts.copy()
    filled = np.zeros(33, int)
    never = []
    for j in range(33):
        g = good[:, j]
        filled[j] = int((~g).sum())
        if g.all():
            continue
        if g.any():
            for c in range(3):
                out[~g, j, c] = np.interp(times[~g], times[g], pts[g, j, c])
    for j in range(33):
        if not good[:, j].any():
            out[:, j] = rest_rel[j]
            never.append(LANDMARKS[j])
    return out, filled, never


def _resample(times, pts, fps):
    """To the shot's frame rate along a cubic through the captured samples (Catmull-Rom on the capture's own times),
    not straight lines between them: linear interpolation kinks the path at every captured frame, and a fast swing
    resampled 30 -> 24 fps then reads as a pop in the knee and the foot."""
    t0, t1 = times[0], times[-1]
    n = int(math.floor((t1 - t0) * fps + 1e-3)) + 1
    tt = t0 + np.arange(n) / fps
    m = len(times)
    if m < 3:
        out = np.empty((n,) + pts.shape[1:])
        for j in range(pts.shape[1]):
            for c in range(3):
                out[:, j, c] = np.interp(tt, times, pts[:, j, c])
        return out
    # tangents (non-uniform Catmull-Rom; one-sided at the ends)
    dt = np.diff(times)
    tan = np.empty_like(pts)
    tan[1:-1] = (pts[2:] - pts[:-2]) / (times[2:] - times[:-2])[:, None, None]
    tan[0] = (pts[1] - pts[0]) / dt[0]
    tan[-1] = (pts[-1] - pts[-2]) / dt[-1]
    k = np.clip(np.searchsorted(times, tt, side="right") - 1, 0, m - 2)
    h = dt[k]
    u = np.clip((tt - times[k]) / h, 0.0, 1.0)[:, None, None]
    h = h[:, None, None]
    h00, h10 = 2 * u ** 3 - 3 * u ** 2 + 1, u ** 3 - 2 * u ** 2 + u
    h01, h11 = -2 * u ** 3 + 3 * u ** 2, u ** 3 - u ** 2
    return h00 * pts[k] + h10 * h * tan[k] + h01 * pts[k + 1] + h11 * h * tan[k + 1]


def _quintic(p0, v0, a0, p1, v1, a1, steps):
    """Points 0..steps of the quintic that leaves p0 with velocity v0 and acceleration a0 (per step) and arrives at p1
    with v1 and a1: a hand-off between two paths that matches where each is going, not only where it is."""
    t = np.arange(steps + 1) / steps
    T = float(steps)
    t3, t4, t5 = t ** 3, t ** 4, t ** 5
    c = lambda x: np.asarray(x, float)[None, :]
    H = [1 - 10 * t3 + 15 * t4 - 6 * t5, t - 6 * t3 + 8 * t4 - 3 * t5, 0.5 * t ** 2 - 1.5 * t3 + 1.5 * t4 - 0.5 * t5,
         0.5 * t3 - t4 + 0.5 * t5, -4 * t3 + 7 * t4 - 3 * t5, 10 * t3 - 15 * t4 + 6 * t5]
    return (H[0][:, None] * c(p0) + H[1][:, None] * c(v0) * T + H[2][:, None] * c(a0) * T * T
            + H[3][:, None] * c(a1) * T * T + H[4][:, None] * c(v1) * T + H[5][:, None] * c(p1))


def _gauss_var(x, sigma):
    """Zero-phase gaussian smoothing with a per-frame sigma (x: (n, ...))."""
    n = len(x)
    out = np.empty_like(x)
    idx = np.arange(n)
    for i in range(n):
        s = max(float(sigma[i]), 1e-3)
        r = int(math.ceil(3 * s))
        lo, hi = max(0, i - r), min(n, i + r + 1)
        w = np.exp(-0.5 * ((idx[lo:hi] - i) / s) ** 2)
        out[i] = np.tensordot(w / w.sum(), x[lo:hi], axes=(0, 0))
    return out


def _smooth(pts, fps, o):
    """Heavier where a landmark is slow (removes jitter), lighter where it is fast (keeps accents)."""
    scale = fps / 24.0
    out = np.empty_like(pts)
    for j in range(pts.shape[1]):
        p = pts[:, j]
        pre = _gauss_var(p, np.full(len(p), 1.0 * scale))
        v = np.zeros(len(p))
        if len(p) > 1:
            v[1:] = np.linalg.norm(np.diff(pre, axis=0), axis=1) * fps
            v[0] = v[1]
        r = int(math.ceil(2 * o["smooth_slow"] * scale))          # light near any fast moment, so a heavy kernel
        v = np.array([v[max(0, i - r):i + r + 1].max() for i in range(len(v))])   # never blurs a start or a stop
        k = np.clip(v / o["fast_speed"], 0, 1)
        sig = (o["smooth_slow"] + (o["smooth_fast"] - o["smooth_slow"]) * k) * scale
        out[:, j] = _gauss_var(p, sig)
    return out


def _gauss(x, sigma):
    return _gauss_var(x, np.full(len(x), sigma)) if sigma > 0 and len(x) > 1 else x


# ---------- one frame: the rig's pose from the landmarks (hip-relative, root at rest) ----------
class _Solver:
    def __init__(self, rig: _Rig):
        self.rig = rig
        rp = rig.rest_points()
        self.rp = rp
        mid = lambda a, b: (rp[a] + rp[b]) / 2
        self.hip_mid_rest = mid("left_hip", "right_hip")
        self.up_rest = _unit(mid("left_shoulder", "right_shoulder") - self.hip_mid_rest)
        self.hipx_rest = rp["left_hip"] - rp["right_hip"]
        self.shx_rest = rp["left_shoulder"] - rp["right_shoulder"]
        self.head_pair = "ear"                      # the head's turn from the ears, or the eyes when an ear is hidden
        self._head_rest()
        self.foot_rest, self.hand_rest = {}, {}
        for s in SIDES:
            n = _SIDE[s]
            fwd = rp[f"{n}_foot_index"] - rp[f"{n}_heel"]
            self.foot_rest[s] = (fwd, rp[f"{n}_ankle"] - rp[f"{n}_heel"])
            w = rp[f"{n}_wrist"]
            hf = (rp[f"{n}_index"] + rp[f"{n}_pinky"]) / 2 - w
            self.hand_rest[s] = (hf, np.cross(rp[f"{n}_index"] - w, rp[f"{n}_pinky"] - w))

    def _head_rest(self):
        rp = self.rp
        a, b = f"left_{self.head_pair}", f"right_{self.head_pair}"
        self.earx_rest = rp[a] - rp[b]
        self.head_up_rest = np.cross(rp["nose"] - (rp[a] + rp[b]) / 2, self.earx_rest)

    def solve(self, q: dict) -> dict:
        """q: landmark name -> armature-space point, hip-relative (the hip midpoint at the origin)."""
        rig, R = self.rig, self.rig.rest
        mid = lambda a, b: (q[a] + q[b]) / 2
        hip_mid = mid("left_hip", "right_hip")
        up = mid("left_shoulder", "right_shoulder") - hip_mid
        hipx = q["left_hip"] - q["right_hip"]
        full = _from_frames(hipx, up, self.hipx_rest, self.up_rest)
        level = _from_frames(hipx, np.array([0, 0, 1.0]), self.hipx_rest, np.array([0, 0, 1.0]))
        r_pelvis = _slerp_m(level, full, 0.5)
        r_chest = _from_frames(q["left_shoulder"] - q["right_shoulder"], up, self.shx_rest, self.up_rest)
        a, b = f"left_{self.head_pair}", f"right_{self.head_pair}"
        earx = q[a] - q[b]
        r_head = _from_frames(earx, np.cross(q["nose"] - mid(a, b), earx), self.earx_rest, self.head_up_rest)
        world_rot = {HIPS: r_pelvis, SPINE2: _slerp_m(r_pelvis, r_chest, 0.5), SPINE3: r_chest,
                     NECK: _slerp_m(r_chest, r_head, 0.5), HEAD: r_head}
        M = {}
        M[HIPS] = _m4(r_pelvis @ R[HIPS][:3, :3], R[HIPS][:3, 3])
        M[SPINE1] = M[HIPS] @ rig.parent_rest_chain(SPINE1)
        for b in (SPINE2, SPINE3, NECK, HEAD):
            par = rig.bones[b]["parent"]
            at = M[par] @ rig.parent_rest_chain(b)
            M[b] = _m4(world_rot[b] @ R[b][:3, :3], at[:3, 3])
        out = {"M": M, "rot": world_rot}
        hips_inv = M[HIPS] @ np.linalg.inv(R[HIPS])
        chest_inv = M[SPINE3] @ np.linalg.inv(R[SPINE3])
        for s in SIDES:
            n = _SIDE[s]
            hip = _pt(hips_inv, rig.head[f"{s} Thigh 1"])
            knee = hip + rig.len[s, "thigh"] * _unit(q[f"{n}_knee"] - q[f"{n}_hip"])
            ankle = knee + rig.len[s, "shin"] * _unit(q[f"{n}_ankle"] - q[f"{n}_knee"])
            f0, u0 = self.foot_rest[s]
            r_foot = _from_frames(q[f"{n}_foot_index"] - q[f"{n}_heel"], q[f"{n}_ankle"] - q[f"{n}_heel"], f0, u0)
            a_rest = rig.head[f"{s} Foot 1"]
            heel = ankle + r_foot @ (rig.head[f"{s} Foot End"] - a_rest)
            ball = ankle + r_foot @ (rig.head[f"{s} Toe 1"] - a_rest)
            sh = _pt(chest_inv, rig.head[f"{s} UpperArm 1"])
            elbow = sh + rig.len[s, "upper"] * _unit(q[f"{n}_elbow"] - q[f"{n}_shoulder"])
            wrist = elbow + rig.len[s, "fore"] * _unit(q[f"{n}_wrist"] - q[f"{n}_elbow"])
            w = q[f"{n}_wrist"]
            h0, n0 = self.hand_rest[s]
            r_hand = _from_frames((q[f"{n}_index"] + q[f"{n}_pinky"]) / 2 - w,
                                  np.cross(q[f"{n}_index"] - w, q[f"{n}_pinky"] - w), h0, n0)
            out[s] = {"hip": hip, "knee": knee, "ankle": ankle, "r_foot": r_foot, "heel": heel, "ball": ball,
                      "shoulder": sh, "elbow": elbow, "wrist": wrist, "r_hand": r_hand}
        return out


# ---------- contacts ----------
def _runs(mask):
    out, start = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append([start, i - 1])
            start = None
    return out


def _contacts(heel_h, ball_h, ankle_z, fps, o, ankle=None):
    """Planted frames per side: the foot is flat, at (or near) the lowest foot's height, and not moving up or down;
    with ``ankle`` (hip-relative positions), a plant also ends where the foot starts moving against the body."""
    flat = {s: np.maximum(heel_h[s], ball_h[s]) for s in SIDES}
    low = {s: np.minimum(heel_h[s], ball_h[s]) for s in SIDES}
    ground = np.minimum(low["L"], low["R"])
    floor = float(np.percentile(ground, 10))
    out = {}
    for s in SIDES:
        rel = flat[s] - ground
        vz = np.gradient(ankle_z[s] - ground) * fps if len(ground) > 1 else np.zeros(1)
        m = np.zeros(len(rel), bool)
        on = False
        for i in range(len(rel)):
            near_floor = low[s][i] < floor + 0.08
            still = abs(vz[i]) < o["contact_speed"]
            on = (rel[i] < (o["contact_exit"] if on else o["contact_enter"])) and near_floor and still
            m[i] = on
        for a, b in _runs(~m):                     # brief gaps inside a contact are tracking noise
            if a > 0 and b < len(m) - 1 and b - a + 1 <= 2:
                m[a:b + 1] = True
        if ankle is not None and len(rel) > 2:
            # a foot that's still low but already swinging (or still sliding in to land) isn't planted: in the
            # hips' frame a planted foot moves with the body, steadily; trim a plant's ends where it moves otherwise
            v = np.gradient(ankle[s], axis=0) * fps
            for a, b in _runs(m):
                med = np.median(v[a:b + 1], axis=0)
                off = np.linalg.norm(v - med, axis=1)
                a0, b0 = a, b
                while 0 < a <= b and off[a] > o["contact_slip"]:       # (a plant the clip starts or ends in
                    a += 1                                              # isn't trimmed: no lift-off to see there)
                while a <= b < len(rel) - 1 and off[b] > o["contact_slip"]:
                    b -= 1
                m[a0:a] = False
                m[b + 1:b0 + 1] = False
        for a, b in _runs(m):
            if b - a + 1 < o["min_contact"]:
                m[a:b + 1] = False
        out[s] = m
    return out, low


# ---------- the whole clip ----------
TUNING = {"trim": None, "smoothing": 1.0, "foot_lock": True, "hands_off_body": True, "toes_clear": True}
SMOOTHING_RANGE = (0.0, 3.0)


def tuning(options: dict | None) -> dict:
    """The filmmaker's technical settings for a transfer, checked: trim [first, last] (captured frames, 1-based,
    inclusive; None = all), smoothing (a multiplier on the smoothing strength, 0 = none, 1 = the default) and
    foot_lock (planted feet stay where they land) and hands_off_body (a hand the rig's proportions would put inside its
    torso or a thigh is kept just above it) and toes_clear (a swinging foot the rig's proportions would scuff along the
    floor is lifted just clear of it). Raises ValueError for values that can't be used."""
    o = dict(TUNING, **{k: v for k, v in (options or {}).items() if k in TUNING and v is not None})
    if o["trim"] is not None:
        try:
            a, b = (int(x) for x in o["trim"])
        except (TypeError, ValueError):
            raise ValueError("Trim takes the first and last captured frame.") from None
        if a < 1 or b < a + 1:
            raise ValueError("Trim: the last captured frame must come after the first.")
        o["trim"] = [a, b]
    try:
        o["smoothing"] = float(o["smoothing"])
    except (TypeError, ValueError):
        raise ValueError("Smoothing is a number.") from None
    lo, hi = SMOOTHING_RANGE
    if not lo <= o["smoothing"] <= hi:
        raise ValueError(f"Smoothing goes from {lo:g} (none) to {hi:g} (heavy); 1 is the default.")
    o["foot_lock"] = bool(o["foot_lock"])
    o["hands_off_body"] = bool(o["hands_off_body"])
    o["toes_clear"] = bool(o["toes_clear"])
    return o


def body_capsules(rig) -> list[dict]:
    """The torso (two capsules) and the thighs, sized from the skeleton, in motioncheck's body-part format."""
    h = rig.head
    measure = {"hip_half": float(np.linalg.norm(h["L Thigh 1"] - h["R Thigh 1"])) / 2,
               "shoulder_half": float(np.linalg.norm(h["L UpperArm 1"] - h["R UpperArm 1"])) / 2,
               "thigh": float((rig.len["L", "thigh"] + rig.len["R", "thigh"]) / 2)}
    return [{"part": part, "from": a, "to": b, "across": list(across) if across else None,
             "span": [0.15, 0.9] if "thigh" in part else [0.0, 1.0], "center": [0.0, 0.0],
             "half_width": round(measure[m] * w, 4), "half_depth": round(measure[m] * d, 4)}
            for part, a, b, across, m, w, d in BODY_FROM_SKELETON]


def _out_of(p: np.ndarray, J: dict, part: dict, clearance: float, band: float = 0.03) -> np.ndarray:
    """Per frame, the move (m) that keeps point p out of a body part, ``clearance`` above its surface, straight out
    from its axis. The limit is soft (like a leg's reach): a point well clear isn't moved, one coming close slows over
    ``band`` and one that would go in rests just above the surface, so a hand settles onto the body instead of
    stopping dead on it. Beyond the part's ends it fades out."""
    a, b = J[part["from"]], J[part["to"]]
    axis = b - a
    length = np.maximum(np.linalg.norm(axis, axis=1), 1e-9)
    u = axis / length[:, None]
    t = np.einsum("ij,ij->i", p - a, u) / length
    d = p - (a + u * (t * length)[:, None])
    hw, hd = float(part["half_width"]), float(part.get("half_depth") or part["half_width"])
    across = part.get("across")
    if across:
        x = J[across[1]] - J[across[0]]
        x = x - u * np.einsum("ij,ij->i", x, u)[:, None]
        x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
    else:                                                       # round: any direction across will do
        x = np.cross(u, np.array([0.0, 0.0, 1.0]))
        x[np.linalg.norm(x, axis=1) < 1e-6] = [1.0, 0.0, 0.0]
        x /= np.linalg.norm(x, axis=1, keepdims=True)
    y = np.cross(u, x)
    cx, cy = part.get("center") or (0.0, 0.0)
    dx, dy = np.einsum("ij,ij->i", d, x) - cx, np.einsum("ij,ij->i", d, y) - cy
    dead = np.hypot(dx, dy) < 1e-6
    dy = np.where(dead, -1e-6, dy)                              # dead centre: out the front (-y is forward)
    r = np.hypot(dx, dy)
    e = np.sqrt((dx / hw) ** 2 + (dy / hd) ** 2)
    rho = r / e                                                 # the surface's distance from the axis that way
    above = r - rho                                             # how far above the surface (negative: inside)
    # a soft floor at the clearance: untouched from clearance + band up, held at the clearance from clearance - band
    # down, and a smooth (quadratic) blend between, so the hand slows over 2 x band as it comes in
    q = above - clearance
    lifted = np.where(q >= band, above, np.where(q <= -band, clearance, clearance + (q + band) ** 2 / (4 * band)))
    gain = lifted - above
    lo, hi = part.get("span") or (0.0, 1.0)
    edge = 0.1
    st = lambda q: np.clip(q, 0, 1) ** 2 * (3 - 2 * np.clip(q, 0, 1))
    gain *= st((t - lo) / edge + 0.5) * st((hi - t) / edge + 0.5)          # fades out past the part's ends
    gain[gain < 5e-4] = 0.0
    k = gain / r
    return (dx * k)[:, None] * x + (dy * k)[:, None] * y


# the stick figure in a plan's preview: points per frame (armature space) and the lines between them
PREVIEW_BONES = [("head", "neck"), ("neck", "L shoulder"), ("neck", "R shoulder"), ("neck", "hips"),
                 ("hips", "L hip"), ("hips", "R hip")] + [
    (f"{s} {a}", f"{s} {b}") for s in SIDES for a, b in (("shoulder", "elbow"), ("elbow", "wrist"), ("hip", "knee"), ("knee", "ankle"))]


def retarget(capture: dict, skeleton: dict, fps: float = 24.0, body: list | None = None, **options) -> dict:
    """capture.json (as a dict) + rig_skeleton() -> the plan apply_body.py keys (see the module docstring).
    ``trim``, ``smoothing``, ``foot_lock`` and ``hands_off_body`` (see ``tuning``) tune the transfer; they're recorded
    in plan["options"]. ``body``: the rig's torso and thighs as capsules (motioncheck's format, measured from the mesh
    at the rest pose in armature space by motion_check.py's "body" mode), for keeping the hands out of them; by default
    they're sized from the skeleton (report["body_from"] says which)."""
    tune = tuning({k: options.pop(k) for k in list(options) if k in TUNING})
    o = dict(DEFAULTS, **{k: v for k, v in options.items() if v is not None})
    o["smooth_slow"] *= tune["smoothing"]
    o["smooth_fast"] *= tune["smoothing"]
    rig = _Rig(skeleton)
    solver = _Solver(rig)
    rest_pts = rig.rest_points()
    rest_rel = np.array([rest_pts[n] - solver.hip_mid_rest for n in LANDMARKS])
    times, pts, good = _load(capture, o["visibility"])
    source_frames = len(times)
    if tune["trim"]:
        a, b = tune["trim"]
        if b > len(times):
            raise ValueError(f"Trim: the capture has {len(times)} frames, so the last can be at most {len(times)}.")
        times, pts, good = times[a - 1:b], pts[a - 1:b], good[a - 1:b]
        if not good.any():
            raise ValueError("No frame inside the trim has a visible body.")
    pts, filled, never = _fill(times, pts, good, rest_rel)
    seen = lambda *names: not any(n in never for n in names)
    cover = {"torso": seen("left_hip", "right_hip", "left_shoulder", "right_shoulder")}
    if not cover["torso"]:
        raise ValueError("The capture never sees the performer's hips and shoulders, so there is no body to follow.")
    for s in SIDES:
        n_ = _SIDE[s]
        cover[s, "leg"] = seen(*(f"{n_}_{k}" for k in ("knee", "ankle", "heel", "foot_index")))
        cover[s, "arm"] = seen(*(f"{n_}_{k}" for k in ("elbow", "wrist")))
        # the hand's turn comes from the index and pinky knuckles, which MediaPipe often loses: only when mostly seen
        cover[s, "hand"] = min(good[:, LM[f"{n_}_index"]].mean(), good[:, LM[f"{n_}_pinky"]].mean()) >= 0.7
    if seen("nose", "left_ear", "right_ear"):
        cover["head"] = True
    elif seen("nose", "left_eye", "right_eye"):
        solver.head_pair, cover["head"] = "eye", True
        solver._head_rest()
    else:
        cover["head"] = False
    legs = cover["L", "leg"] and cover["R", "leg"]
    pts = pts - ((pts[:, LM["left_hip"]] + pts[:, LM["right_hip"]]) / 2)[:, None, :]
    pts = _resample(times, pts, fps)
    n = len(pts)
    base = solver.hip_mid_rest
    solve = lambda p: [solver.solve({name: base + p[i, j] for j, name in enumerate(LANDMARKS)}) for i in range(n)]
    # contacts are found on lightly smoothed feet (heavy smoothing would blur when a foot lands and lifts)
    light = solve(_gauss(pts, 0.7 * fps / 24))
    sol = solve(_smooth(pts, fps, o))

    def heights(sl):
        arr = lambda s, k: np.array([f[s][k] for f in sl])
        heel = {s: arr(s, "heel")[:, 2] - rig.head[f"{s} Foot End"][2] for s in SIDES}
        ball = {s: arr(s, "ball")[:, 2] - rig.head[f"{s} Toe 1"][2] for s in SIDES}
        return heel, ball, {s: arr(s, "ankle") for s in SIDES}

    lh, lb, la = heights(light)
    planted, _ = _contacts(lh, lb, {s: la[s][:, 2] for s in SIDES}, fps, o, {s: la[s] for s in SIDES})
    if not legs:                                    # no feet, no contacts and no travel (the hips keep their place)
        planted = {s: np.zeros(n, bool) for s in SIDES}
    heel_h, ball_h, ankle = heights(sol)
    low = {s: np.minimum(heel_h[s], ball_h[s]) for s in SIDES}

    # root motion: the planted feet stay put, so the body travels by what they push. Each planted foot's speed comes
    # from a straight-line fit inside its own contact (raw landmarks, never smoothed across a landing or a lift).
    raw_sol = solve(pts)
    raw = heights(raw_sol)[2]
    # the ball of the foot pushes: it stays put while the heel rises (the ankle moves as the foot rolls over it)
    raw_ball = {s: np.array([f[s]["ball"] for f in raw_sol]) for s in SIDES}
    raw_heel = {s: np.array([f[s]["heel"] for f in raw_sol]) for s in SIDES}
    ground = np.minimum(low["L"], low["R"])

    def fit_push(push, s, runs, point, late=None):
        """The body's speed from a held point's (straight-line fits inside each run); with ``late``, the first half
        of each run fits ``point`` and the second half ``late``."""
        for a, b in runs:
            for i in range(a, b + 1):
                p = point if late is None or i < (a + b) / 2 else late
                lo, hi = max(a, i - 3), min(b, i + 3)
                if hi - lo < 1:
                    continue
                tt = np.arange(lo, hi + 1)
                push[s][i] = -np.polyfit(tt, p[lo:hi + 1, :2], 1)[0]

    def travel(push):
        root = np.zeros((n, 3))
        # a clip that starts mid-stride (a foot not yet flat) is already travelling: until the first plant pushes,
        # the body moves at that plant's first speed
        first = next((push[s][i] for i in range(n) for s in SIDES if not np.isnan(push[s][i, 0])), np.zeros(2))
        vel = np.array(first)
        since = 0
        for i in range(1, n):
            both = [s for s in SIDES if not np.isnan(push[s][i, 0])]
            if both:
                d = np.mean([push[s][i] for s in both], axis=0)
                vel, since = d, 0
            else:
                since += 1
                d = vel * (1.0 if since <= fps / 2 else max(0.0, 1 - (since - fps / 2) / (fps / 2)))
            root[i, :2] = root[i - 1, :2] + d
        return root

    def rolls(root):
        """Where a foot rolls on the ground, down but not flat: over its ball as the heel lifts, and onto the flat from
        the heel as it lands (the toes up), the ball or the heel still in the world."""
        speed = lambda p: np.r_[0.0, np.linalg.norm(np.diff(p[:, :2] + root[:, :2], axis=0), axis=1) * fps]
        rolling = {s: (ball_h[s] - ground < o["contact_exit"]) & (speed(raw_ball[s]) < o["contact_slip"]) & ~planted[s]
                   & (heel_h[s] >= ball_h[s]) for s in SIDES}
        striking = {s: (heel_h[s] - ground < o["contact_exit"]) & (speed(raw_heel[s]) < o["contact_slip"]) & ~planted[s]
                    & (ball_h[s] > heel_h[s]) for s in SIDES}
        return rolling, striking

    push = {s: np.full((n, 2), np.nan) for s in SIDES}
    for s in SIDES:
        # a plant is found a frame or two before the toes are quite down, and held into the first frames of the heel
        # rising: early in it the heel is what's still, late in it the ball
        fit_push(push, s, _runs(planted[s]), raw_heel[s], raw_ball[s])
    root = travel(push)
    # a heel strike pushes too (the heel is held while the toes come down): found on the travel so far, then the
    # travel again with it
    rolling, striking = rolls(root)
    if legs:
        for s in SIDES:
            fit_push(push, s, [r for r in _runs(striking[s]) if r[1] - r[0] >= 2], raw_heel[s])
        root = travel(push)
        rolling, striking = rolls(root)
    # rolling and striking feet are down, held on the ball or the heel: they carry the body's height too
    down = {s: planted[s] | ((rolling[s] | striking[s]) if legs else False) for s in SIDES}
    any_c = planted["L"] | planted["R"]
    any_d = down["L"] | down["R"]
    if any_c.any():
        zs = np.array([-np.mean([low[s][i] for s in SIDES if down[s][i]]) if any_d[i] else np.nan for i in range(n)])
        idx = np.arange(n)
        root[:, 2] = np.interp(idx, idx[any_d], zs[any_d])
    else:
        root[:, 2] = -np.minimum(low["L"], low["R"])
    root[:, 2] = _gauss(root[:, 2], 1.0 * fps / 24)

    # feet: locked where they land, eased in and out of the lock. The ease is a correction on top of the free foot's own
    # path (so it still lifts and swings as performed) that fades out with a quintic: the foot leaves the lock at rest
    # and joins the free path with its velocity and acceleration (lifting off towards where it is going, landing from
    # where it was coming), so the knee and the foot don't snap as the lock lets go. Between two plants closer than
    # both eases, the two corrections share the gap.
    tgt = {s: ankle[s] + root for s in SIDES}
    frot = {s: [f[s]["r_foot"] for f in sol] for s in SIDES}
    segs = {s: _runs(planted[s]) for s in SIDES}
    k = max(1, int(round(o["blend"] * fps / 24)))
    smoother = lambda t: t * t * t * (t * (6 * t - 15) + 10)
    zero = np.zeros(3)
    for s in SIDES if tune["foot_lock"] else ():
        free_p, free_r = tgt[s].copy(), list(frot[s])
        fvel = np.gradient(free_p, axis=0) if n > 1 else np.zeros_like(free_p)
        facc = np.gradient(fvel, axis=0) if n > 2 else np.zeros_like(free_p)
        corr = np.zeros_like(free_p)
        # the ball of the foot from the ankle, at rest: the sole under the toe joint (on the floor the rig stands on,
        # z = 0 in its rest pose), which is what a rolling foot pivots on
        toe = np.array([*rig.head[f"{s} Toe 1"][:2], 0.0]) - rig.head[f"{s} Foot 1"]
        # heel-off: after a plant (or from the first frame) the heel rises while the ball stays down and still; the
        # ball is held where it is and the ankle rolls over it, so the ball doesn't slide either
        ball_world = raw_ball[s] + root
        # heel strike: before a plant the heel is down and still while the toes are still up; the heel is held where
        # the plant puts it and the ankle rolls over it into the flat plant (a foot that snaps flat pops the knee)
        heel = np.array([*rig.head[f"{s} Foot End"][:2], 0.0]) - rig.head[f"{s} Foot 1"]
        heel_world = raw_heel[s] + root
        locks = []
        starts = [(a, b) for a, b in segs[s]]
        if n and rolling[s][0] and not planted[s][0]:
            starts.insert(0, (0, -1))                                   # the clip starts with the heel up
        last = -1                                                       # the last frame the previous lock holds
        for idx, (a, b) in enumerate(starts):
            if b >= 0:                                                  # the heel strike before this plant
                h0 = a
                while h0 - 1 > last and striking[s][h0 - 1]:
                    h0 -= 1
                # a plant is found while the toes are still a few millimetres up: the strike's roll goes on until the
                # foot is flat, and the plant is held flat
                f0 = next((i for i in range(a, b + 1) if ball_h[s][i] - heel_h[s][i] < o["flat"]), a)
                lock_p, lock_r = (raw[s][f0:b + 1] + root[f0:b + 1]).mean(axis=0), free_r[f0]
                heel_at = lock_p + lock_r @ heel
                for j, i in enumerate(range(h0, f0), 1):
                    r = _slerp_m(free_r[i], lock_r, smoother(j / (f0 - h0 + 1)))
                    frot[s][i] = r
                    corr[i] = heel_at - r @ heel - free_p[i]
                segs[s][idx - (len(starts) - len(segs[s]))] = [f0, b]  # the flat plant
                a = f0
            else:
                h0 = a
            e = b
            while e + 1 < n and rolling[s][e + 1]:
                e += 1
            if b >= 0:
                corr[a:b + 1] = lock_p - free_p[a:b + 1]
                for i in range(a, b + 1):
                    frot[s][i] = lock_r
                ball = lock_p + lock_r @ toe
            else:
                lock_r, ball = free_r[0], ball_world[0:e + 1].mean(axis=0)
            for j, i in enumerate(range(b + 1, e + 1), 1):
                r = _slerp_m(lock_r, free_r[i], smoother(j / (e - b + 1))) if b >= 0 else free_r[i]
                frot[s][i] = r
                corr[i] = ball - r @ toe - free_p[i]
            locks.append((h0 if b >= 0 else 0, e, b >= 0, e > b, h0 < a))
            last = e
        tail = n
        while tail - 1 > last and striking[s][tail - 1]:                   # the clip ends on a heel strike
            tail -= 1
        if 0 < tail < n and n - tail >= 2:
            heel_at = heel_world[tail:].mean(axis=0)
            for i in range(tail, n):
                corr[i] = heel_at - free_r[i] @ heel - free_p[i]
            locks.append((tail, n - 1, False, False, True))
        for idx, (a, b, _, rolled, _) in enumerate(locks):
            nxt = locks[idx + 1][0] if idx + 1 < len(locks) else n
            gap = nxt - b                                   # frames from the last held one to the next plant
            w = gap if (nxt < n and gap <= 2 * (k + 1)) else min(k + 1, n - 1 - b)
            if w >= 1:                                      # lift-off: the lock's offset fades out
                if rolled and b >= 2:                       # leaving a roll: the ankle is already moving with it
                    cv, ca = corr[b] - corr[b - 1], corr[b] - 2 * corr[b - 1] + corr[b - 2]
                else:
                    cv, ca = -fvel[b], -facc[b]
                c = _quintic(corr[b], cv, ca, zero, zero, zero, w)
                r_end = frot[s][b]
                for j in range(1, w):
                    corr[b + j] += c[j]
                    if not planted[s][b + j]:
                        frot[s][b + j] = _slerp_m(r_end, free_r[b + j], smoother(j / w))
        for idx, (a, b, flat, _, struck) in enumerate(locks):
            if not (flat or struck):
                continue
            prv = locks[idx - 1][1] if idx else -1
            gap = a - prv
            w = gap if (prv >= 0 and gap <= 2 * (k + 1)) else min(k + 1, a)
            lock_r = frot[s][a]
            if w >= 1:                                      # landing: the lock's offset fades in
                if struck and a + 2 <= b:                   # onto a heel strike: the ankle is already rolling with it
                    cv, ca = corr[a + 1] - corr[a], corr[a + 2] - 2 * corr[a + 1] + corr[a]
                else:
                    cv, ca = -fvel[a], -facc[a]
                c = _quintic(zero, zero, zero, corr[a], cv, ca, w)
                for j in range(1, w):
                    i = a - w + j
                    corr[i] += c[j]
                    if not planted[s][i]:
                        frot[s][i] = _slerp_m(frot[s][i], lock_r, smoother(j / w))
        tgt[s] = free_p + corr

    # toes clear of the floor: where a swinging foot's ball or heel would skim the floor while moving fast along it
    # (a toe drag, motioncheck's toe_drag), the foot is lifted just enough, the lift spread over a few frames and eased
    # in and out, fading to nothing before the frames next to a plant
    lifted = {s: 0 for s in SIDES}
    if tune["toes_clear"] and legs and n > 2:
        r = max(1, int(round(2 * fps / 24)))
        for s in SIDES:
            # next to a plant the foot is landing or lifting off: left as captured, and the lift fades out before it
            dist = np.full(n, float(n))
            for i in np.flatnonzero(planted[s]):
                dist = np.minimum(dist, np.abs(np.arange(n) - i))
            near = dist <= r
            need = np.zeros(n)
            for bone in ("Toe 1", "Foot End"):
                sole = np.array([*rig.head[f"{s} {bone}"][:2], 0.0]) - rig.head[f"{s} Foot 1"]
                pt = np.array([tgt[s][i] + frot[s][i] @ sole for i in range(n)])
                floor = float(np.median(pt[planted[s], 2])) if planted[s].any() else 0.0
                d = np.linalg.norm(np.diff(pt[:, :2], axis=0), axis=1) * fps
                speed = np.minimum(np.r_[d[0], d], np.r_[d, d[-1]])
                z = pt[:, 2] - floor
                low = ~near & (speed > o["toe_speed"]) & (z < o["toe_low"])
                for a, b in _runs(low):
                    if b > a:                                   # two frames or more: it drags, not a graze
                        need[a:b + 1] = np.maximum(need[a:b + 1], o["toe_clearance"] - z[a:b + 1])
            if not need.any():
                continue
            spread = np.array([need[max(0, i - r):i + r + 1].max() for i in range(n)])
            lift = np.maximum(_gauss(spread, 1.0 * fps / 24), need)
            fade = np.clip((dist - r) / (r + 1), 0.0, 1.0)              # 0 at a plant's edge, 1 a few frames out
            lift *= fade * fade * (3 - 2 * fade)
            tgt[s][:, 2] += lift
            lifted[s] = int((need > 0).sum())

    # the hips drop where a leg would overreach (no straight-leg pops). The limit is soft: past reach_soft of its
    # length a leg straightens ever more slowly towards reach, never reaching it, so the knee eases into its
    # straightest instead of stopping there in one frame (a hard ceiling snaps the knee angle near straight, where a
    # millimetre of the foot is degrees of knee).
    def soft_reach(x, length):
        lo, hi = o["reach_soft"] * length, o["reach"] * length
        return x if x <= lo else hi - (hi - lo) * math.exp(-(x - lo) / (hi - lo))

    drop = np.zeros(n)
    for i in range(n):
        for s in SIDES if legs else ():
            v = tgt[s][i] - (sol[i][s]["hip"] + root[i])
            d = float(np.linalg.norm(v))
            mx = soft_reach(d, rig.len[s, "thigh"] + rig.len[s, "shin"])
            if d > mx + 1e-9:
                rhs = mx * mx - v[0] ** 2 - v[1] ** 2
                dz = v[2] + math.sqrt(rhs) if rhs > 0 else v[2]
                drop[i] = min(drop[i], dz)
    clamped = int((drop < -1e-4).sum())
    if clamped:
        r = max(1, int(round(2 * fps / 24)))
        eroded = np.array([drop[max(0, i - r):i + r + 1].min() for i in range(n)])
        drop = np.minimum(drop, _gauss(eroded, 1.0 * fps / 24))
    root[:, 2] += drop

    # controls
    R = rig.rest
    ctl = {c: {"location": [], "rotation_quaternion": []} for c in CONTROLS}
    targets = {f"{s} {k}": [] for s in SIDES for k in ("foot", "hand", "knee", "elbow", "heel", "ball")} | {"hips": []}
    pole_pos = {(s, limb): [] for s in SIDES for limb in ("leg", "arm")}
    for i in range(n):
        f, r = sol[i], root[i]
        for s in SIDES:
            hip, knee = f[s]["hip"] + r, f[s]["knee"] + r
            sh, elbow = f[s]["shoulder"] + r, f[s]["elbow"] + r
            wrist = f[s]["wrist"] + r
            v = wrist - sh
            mx = o["reach"] * (rig.len[s, "upper"] + rig.len[s, "fore"])
            if np.linalg.norm(v) > mx:
                wrist = sh + v * (mx / np.linalg.norm(v))
            f[s]["wrist_w"] = wrist
            f[s]["knee_w"], f[s]["elbow_w"] = knee, elbow

    # hands off the body: a wrist (or its knuckles) the rig's proportions put inside the torso or a thigh is pushed
    # out to just above the surface, slowing into it (only for arms the capture drives)
    pushed = {s: 0 for s in SIDES}
    if tune["hands_off_body"] and n:
        J = {"hips": np.array([sol[i]["M"][HIPS][:3, 3] + root[i] for i in range(n)]),
             "chest": np.array([sol[i]["M"][SPINE3][:3, 3] + root[i] for i in range(n)]),
             "neck": np.array([sol[i]["M"][NECK][:3, 3] + root[i] for i in range(n)])}
        for s in SIDES:
            J[f"{s} hip"] = np.array([sol[i][s]["hip"] + root[i] for i in range(n)])
            J[f"{s} knee"] = np.array([sol[i][s]["knee_w"] for i in range(n)])
            J[f"{s} shoulder"] = np.array([sol[i][s]["shoulder"] + root[i] for i in range(n)])
        parts = [b for b in (body or body_capsules(rig)) if b["from"] in J and b["to"] in J
                 and (not b.get("across") or all(j in J for j in b["across"]))]
        knuckle = {s: rig.head[f"{s} FingerB 1"] - rig.head[f"{s} Hand 1"] for s in SIDES}
        for s in SIDES:
            if not cover[s, "arm"]:
                continue
            wr = np.array([sol[i][s]["wrist_w"] for i in range(n)])
            kn = wr + np.array([sol[i][s]["r_hand"] @ knuckle[s] for i in range(n)])
            push = np.zeros_like(wr)
            for part in parts:                  # the largest move any part asks for, for the wrist or its knuckles
                for m in (_out_of(wr, J, part, o["hand_clearance"], o["hand_band"]),
                          _out_of(kn, J, part, o["knuckle_clearance"], o["hand_band"])):
                    bigger = np.linalg.norm(m, axis=1) > np.linalg.norm(push, axis=1)
                    push[bigger] = m[bigger]
            pushed[s] = int((np.linalg.norm(push, axis=1) > 2e-3).sum())         # moved more than 2 mm
            if not pushed[s]:
                continue
            for i in range(n):
                sh = sol[i][s]["shoulder"] + root[i]
                v = wr[i] + push[i] - sh
                mx = o["reach"] * (rig.len[s, "upper"] + rig.len[s, "fore"])
                wrist = wr[i] + push[i] if np.linalg.norm(v) <= mx else sh + v * (mx / np.linalg.norm(v))
                if push[i].any():               # the elbow follows the hand: the arm re-solved for its new reach
                    sol[i][s]["elbow_w"] = _two_bone(sh, sol[i][s]["elbow_w"], wrist, rig.len[s, "upper"], rig.len[s, "fore"])
                sol[i][s]["wrist_w"] = wrist

    for i in range(n):
        f, r = sol[i], root[i]
        for s in SIDES:
            hip, knee = f[s]["hip"] + r, f[s]["knee_w"]
            sh, elbow, wrist = f[s]["shoulder"] + r, f[s]["elbow_w"], f[s]["wrist_w"]
            pole_pos[s, "leg"].append(_pole(hip, knee, tgt[s][i], frot[s][i] @ (R[leg_pole(s)][:3, 3] - rig.head[f"{s} Calf 1"])))
            pole_pos[s, "arm"].append(_pole(sh, elbow, wrist, f[s]["r_hand"] @ (R[arm_pole(s)][:3, 3] - rig.head[f"{s} Forearm 1"])))
    for key in pole_pos:
        pole_pos[key] = _gauss(np.array(pole_pos[key]), 1.0 * fps / 24)

    prev = {}
    for i in range(n):
        f, r = sol[i], root[i]
        M = dict(f["M"])
        M[HIPS] = M[HIPS].copy()
        M[HIPS][:3, 3] += r
        want = {HIPS: M[HIPS]}
        for b in (SPINE2, SPINE3, NECK, HEAD):
            want[b] = M[b]
        for s in SIDES:
            want[foot_target(s)] = _m4(frot[s][i] @ R[foot_target(s)][:3, :3], tgt[s][i])
            want[leg_pole(s)] = _m4(R[leg_pole(s)][:3, :3], pole_pos[s, "leg"][i])
            want[hand_target(s)] = _m4(f[s]["r_hand"] @ R[hand_target(s)][:3, :3], f[s]["wrist_w"])
            want[arm_pole(s)] = _m4(R[arm_pole(s)][:3, :3], pole_pos[s, "arm"][i])
        posed = {}
        for b in CONTROLS:
            par = rig.bones[b]["parent"]
            if par is None:
                parent = np.eye(4)
            else:
                parent = _posed(rig, par, posed, want)
            basis = np.linalg.inv(parent @ rig.parent_rest_chain(b)) @ want[b]
            posed[b] = want[b]
            qt = quat_from_matrix(basis)
            if b in prev and np.dot(prev[b], qt) < 0:
                qt = -qt
            prev[b] = qt
            ctl[b]["location"].append([round(float(x), 5) for x in basis[:3, 3]])
            ctl[b]["rotation_quaternion"].append([round(float(x), 5) for x in qt])
        for s in SIDES:
            targets[f"{s} foot"].append([round(float(x), 5) for x in tgt[s][i]])
            targets[f"{s} hand"].append([round(float(x), 5) for x in f[s]["wrist_w"]])
            targets[f"{s} knee"].append([round(float(x), 5) for x in f[s]["knee_w"]])
            targets[f"{s} elbow"].append([round(float(x), 5) for x in f[s]["elbow_w"]])
            for part, bone in (("heel", "Foot End"), ("ball", "Toe 1")):     # the sole's ground points, as keyed
                sole = np.array([*rig.head[f"{s} {bone}"][:2], 0.0]) - rig.head[f"{s} Foot 1"]
                targets[f"{s} {part}"].append([round(float(x), 5) for x in tgt[s][i] + frot[s][i] @ sole])
        targets["hips"].append([round(float(x), 5) for x in M[HIPS][:3, 3]])

    slide = 0.0
    for s in SIDES:
        for a, b in segs[s]:
            seg = np.array(targets[f"{s} foot"][a:b + 1])
            slide = max(slide, float(np.abs(seg - seg[0]).max()))
    dropped = {LANDMARKS[j]: int(filled[j]) for j in range(33) if filled[j]}
    travel = root[-1, :2] - root[0, :2]
    report = {
        "frames": n, "fps": fps, "source_frames": len(times), "source_fps": round((len(times) - 1) / max(times[-1] - times[0], 1e-9), 3),
        "captured_frames": source_frames,
        "dropped_landmarks": dropped, "never_seen": never,
        "contacts": {s: len(segs[s]) for s in SIDES}, "planted_frames": {s: int(planted[s].sum()) for s in SIDES},
        "airborne_frames": int((~any_c).sum()), "hips_lowered_frames": clamped,
        "travel_m": round(float(np.linalg.norm(travel)), 3), "max_planted_slide_m": round(slide, 5),
        "hands_kept_off_body_frames": pushed,
        "toes_lifted_frames": lifted,
        # what the hands were kept off: the character's mesh (measured in Blender) or the skeleton's estimate
        "body_from": ("mesh" if body else "skeleton") if tune["hands_off_body"] else None,
    }
    # only what the capture covers is keyed: an unseen limb keeps the file's own animation
    skip = {}
    for s in SIDES:
        if not cover[s, "leg"]:
            skip.update({foot_target(s): f"the {_SIDE[s]} leg isn't in the capture", leg_pole(s): f"the {_SIDE[s]} leg isn't in the capture"})
        if not cover[s, "arm"]:
            skip.update({hand_target(s): f"the {_SIDE[s]} arm isn't in the capture", arm_pole(s): f"the {_SIDE[s]} arm isn't in the capture"})
        elif not cover[s, "hand"]:
            ctl[hand_target(s)].pop("rotation_quaternion")
            skip[hand_target(s) + " rotation"] = f"the {_SIDE[s]} hand's fingers are mostly hidden, so it keeps its own turn"
    if not cover["head"]:
        skip.update({NECK: "the head isn't in the capture", HEAD: "the head isn't in the capture"})
    for b in skip:
        ctl.pop(b, None)
    if not legs:
        ctl[HIPS].pop("location")
        skip[HIPS + " location"] = "the feet aren't in the capture, so the hips keep their place"
    report["not_keyed"] = skip
    if not legs:
        for s in SIDES:
            for k in ("foot", "knee", "heel", "ball"):
                targets.pop(f"{s} {k}")
    # the stick figure for checking the transfer before it's keyed (side and front views in Dolly)
    r3 = lambda v: [round(float(x), 3) for x in v]
    pts_ = {k: [] for k in ("head", "neck", "hips")} | {f"{s} {k}": [] for s in SIDES for k in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")}
    for i in range(n):
        f, r = sol[i], root[i]
        pts_["head"].append(r3(f["M"][HEAD][:3, 3] + r))
        pts_["neck"].append(r3(f["M"][NECK][:3, 3] + r))
        pts_["hips"].append(r3(f["M"][HIPS][:3, 3] + r))
        for s in SIDES:
            pts_[f"{s} shoulder"].append(r3(f[s]["shoulder"] + r))
            pts_[f"{s} elbow"].append(r3(f[s]["elbow_w"]))
            pts_[f"{s} wrist"].append(r3(f[s]["wrist_w"]))
            pts_[f"{s} hip"].append(r3(f[s]["hip"] + r))
            pts_[f"{s} knee"].append(r3(f[s]["knee_w"]))
            pts_[f"{s} ankle"].append(r3(tgt[s][i]))
    preview = {"points": pts_, "bones": [list(b) for b in PREVIEW_BONES], "contacts": {s: segs[s] for s in SIDES},
               "up": "z", "forward": "-y"}
    # without the hips' travel, IK targets (which live in armature space) follow the file's own hips (apply_body.py)
    return {"kind": "body", "version": 1, "rig": skeleton.get("armature", ""), "fps": fps, "frames": n,
            "hips_from": "capture" if legs else "file", "controls": ctl, "targets": targets,
            "contacts": {s: segs[s] for s in SIDES}, "options": tune, "preview": preview, "report": report}


def _two_bone(root, mid, end, l1, l2):
    """The middle joint of a two-bone limb from root to end with these lengths, bending the way ``mid`` does."""
    d = end - root
    L = float(np.linalg.norm(d))
    if L < 1e-9:
        return mid
    u = d / L
    L = min(L, l1 + l2 - 1e-6)
    a = (l1 * l1 + L * L - l2 * l2) / (2 * l1 * L)
    a = min(1.0, max(-1.0, a))
    bend = (mid - root) - np.dot(mid - root, u) * u
    if np.linalg.norm(bend) < 1e-9:
        return mid
    return root + l1 * (a * u + math.sqrt(1 - a * a) * _unit(bend))


def _posed(rig, name, posed, want):
    """A bone's posed armature matrix, for parents that aren't controls (rest relative to their own parents)."""
    if name in posed:
        return posed[name]
    if name in want:
        return want[name]
    par = rig.bones[name]["parent"]
    m = rig.rest[name] if par is None else _posed(rig, par, posed, want) @ rig.parent_rest_chain(name)
    posed[name] = m
    return m


def _pole(root, mid, end, fallback):
    """Where a pole goes: out from the joint in the direction it bends; for a (nearly) straight limb, the end's own
    orientation decides (fallback: the rest pole's offset from the joint, turned with the foot or hand), so a straight
    leg keeps its knee over its toes."""
    a = _unit(end - root)
    bend = (mid - root) - np.dot(mid - root, a) * a
    fb = fallback - np.dot(fallback, a) * a
    bl = np.linalg.norm(bend)
    w = min(1.0, max(0.0, (bl - 0.01) / 0.03))
    if bl < 1e-9 or np.dot(bend, fb) < 0:
        w = 0.0
    bent = mid + _unit(bend) * np.linalg.norm(fallback) if bl > 1e-9 else mid + fallback
    return (1 - w) * (mid + fallback) + w * bent


def summary(plan: dict) -> str:
    r = plan["report"]
    c = r["contacts"]
    skip = r.get("not_keyed") or {}
    out = f"{r['frames']} frames at {r['fps']:g} fps from {r['source_frames']} captured; "
    if HIPS + " location" in skip:
        out += "no feet in the capture, so the hips stay where they are"
    else:
        out += f"{c['L'] + c['R']} foot contacts (left {c['L']}, right {c['R']}), travel {r['travel_m']:.2f} m"
    limbs = sorted({v.split(" isn't")[0].removeprefix("the ") for k, v in skip.items() if " isn't" in v})
    if limbs:
        out += "; not keyed (not in the capture): " + ", ".join(limbs)
    hands = [s_ for s_ in SIDES if hand_target(s_) + " rotation" in skip]
    if hands:
        out += "; " + " and ".join(_SIDE[s_] for s_ in hands) + (" hands keep" if len(hands) > 1 else " hand keeps") + " their own turn (fingers mostly hidden)"
    if r["dropped_landmarks"]:
        out += f"; {len(r['dropped_landmarks'])} landmarks filled where hidden"
    kept = {s_: c_ for s_, c_ in (r.get("hands_kept_off_body_frames") or {}).items() if c_}
    if kept:
        out += "; " + " and ".join(f"{_SIDE[s_]} hand" for s_ in sorted(kept)) + " kept off the body (" \
            + ", ".join(f"{c_} frames" for _, c_ in sorted(kept.items())) + ")" \
            + (" (the body estimated from the skeleton)" if r.get("body_from") == "skeleton" else "")
    toes = {s_: c_ for s_, c_ in (r.get("toes_lifted_frames") or {}).items() if c_}
    if toes:
        out += "; " + " and ".join(f"{_SIDE[s_]} foot" for s_ in sorted(toes)) + " lifted clear of the floor mid-swing (" \
            + ", ".join(f"{c_} frames" for _, c_ in sorted(toes.items())) + ")"
    t = plan.get("options") or {}
    tuned = ([f"captured frames {t['trim'][0]}–{t['trim'][1]}"] if t.get("trim") else []) \
        + ([f"smoothing ×{t['smoothing']:g}"] if t.get("smoothing", 1.0) != 1.0 else []) \
        + (["feet not locked"] if t.get("foot_lock") is False else []) \
        + (["hands not kept off the body"] if t.get("hands_off_body") is False else []) \
        + (["toes not kept off the floor"] if t.get("toes_clear") is False else [])
    if tuned:
        out += "; tuned: " + ", ".join(tuned)
    return out


# ---------- synthetic captures (tests and checks) ----------
def synthetic_capture(skeleton: dict, kind: str = "walk", seconds: float = 4.0, fps: float = 30.0, noise: float = 0.0,
                      scale: dict | None = None, seed: int = 0, hide: dict | None = None,
                      heel_strike: bool = True, step_height: float = 0.09) -> tuple[dict, dict]:
    """A capture.json made by forward kinematics from known motion on this skeleton, and the truth it came from
    (armature space, per captured frame: ankles, wrists, hips, planted flags (the foot flat on the ground) and swing
    flags (off the ground; between the two, the foot rolls: onto the flat from the heel as it lands, the toes up, and
    over its ball as the heel lifts)).

    kind: "tpose" (the rest pose, still) or "walk" (forward along -Y, planted feet, arm swing, a little head turn).
    scale: the performer's proportions relative to the rig {"leg", "arm", "torso", "all"} (directions are kept).
    step_height: how high (m) the ankle rises mid-swing (a shuffle when it's a centimetre or less).
    hide: {landmark: (first, last)} frames reported with low visibility (and garbage positions).
    heel_strike: the walk lands on the heel, toes up 12°, flat after 12% of the stance (False: lands flat)."""
    rig = _Rig(skeleton)
    rp = rig.rest_points()
    rng = np.random.default_rng(seed)
    sc = dict({"leg": 1.0, "arm": 1.0, "torso": 1.0, "all": 1.0}, **(scale or {}))
    n = int(round(seconds * fps))
    frames, truth = [], {"ankle": {s: [] for s in SIDES}, "wrist": {s: [] for s in SIDES}, "hips": [],
                         "knee": {s: [] for s in SIDES}, "hip": {s: [] for s in SIDES},
                         "planted": {s: [] for s in SIDES}, "swing": {s: [] for s in SIDES}, "fps": fps}
    R = rig.rest
    T, stance, v, step_h = 1.1, 0.62, 0.7, step_height
    heel_off, roll = 0.6, math.radians(28)         # the heel lifts after 60% of the stance, the foot rolls to 28°
    # heel strike: the foot lands on its heel with the toes up and lowers them flat over the first part of the stance
    # (heel_strike=False lands flat-footed, as some captures do)
    strike_end, strike = 0.12, (math.radians(12) if heel_strike else 0.0)
    for i in range(n):
        t = i / fps
        if kind == "tpose":
            pts = dict(rp)
            hips_pos = R[HIPS][:3, 3].copy()
            planted = {"L": True, "R": True}
            swinging = {"L": False, "R": False}
            for s in SIDES:
                for k in ("ankle", "wrist", "knee", "hip"):
                    truth[k][s].append(rp[f"{_SIDE[s]}_{k}"])
        else:
            ph = 2 * math.pi * t / T
            hips_pos = np.array([0.012 * math.sin(ph), -v * t, 0.775 + 0.015 * math.cos(2 * ph)])
            r_p = rot_axis([0, 0, 1], math.radians(5) * math.sin(ph)) @ rot_axis([0, 1, 0], math.radians(3) * math.sin(ph))
            r_c = rot_axis([0, 0, 1], -math.radians(4) * math.sin(ph)) @ r_p
            r_h = rot_axis([1, 0, 0], math.radians(6) * math.sin(0.5 * ph)) @ rot_axis([0, 0, 1], math.radians(10) * math.sin(0.3 * ph))
            M = {HIPS: _m4(r_p @ R[HIPS][:3, :3], hips_pos)}
            M[SPINE1] = M[HIPS] @ rig.parent_rest_chain(SPINE1)
            wr = {SPINE2: _slerp_m(r_p, r_c, 0.5), SPINE3: r_c, NECK: _slerp_m(r_c, r_h, 0.5), HEAD: r_h}
            for b in (SPINE2, SPINE3, NECK, HEAD):
                at = M[rig.bones[b]["parent"]] @ rig.parent_rest_chain(b)
                M[b] = _m4(wr[b] @ R[b][:3, :3], at[:3, 3])
            hips_inv, chest_inv = M[HIPS] @ np.linalg.inv(R[HIPS]), M[SPINE3] @ np.linalg.inv(R[SPINE3])
            head_inv = M[HEAD] @ np.linalg.inv(R[HEAD])
            pts = {k: _pt(head_inv, rp[k]) for k in _HEAD_POINTS}
            planted, swinging = {}, {}
            for s, off in (("L", 0.0), ("R", 0.5)):
                nm = _SIDE[s]
                u = ((t / T) + off) % 1.0                    # 0..stance: on the ground; stance..1: swinging
                k = math.floor((t / T) + off)
                x = (0.1 if s == "L" else -0.1)
                a_rest = rig.head[f"{s} Foot 1"]
                toe_off = rig.head[f"{s} Toe 1"] - a_rest
                smoother = lambda q: q * q * q * (q * (6 * q - 15) + 10)

                def rolled(ank_flat, angle):
                    """The ankle with the heel up by angle, the foot pivoting on the ball of the foot."""
                    toe = ank_flat + toe_off
                    return toe + rot_axis([1, 0, 0], angle) @ (-toe_off)

                heel_v = rig.head[f"{s} Foot End"] - a_rest

                def struck(ank_flat, angle):
                    """The ankle with the toes up by angle, the foot pivoting on the heel."""
                    heel = ank_flat + heel_v
                    return heel + rot_axis([1, 0, 0], -angle) @ (-heel_v)

                if u < stance:
                    tm = (k + stance / 2 - off) * T          # time at mid-stance (hips over the foot)
                    flat = np.array([x, -v * tm, rp[f"{nm}_ankle"][2]])
                    # heel-off: late in the stance the heel rises and the foot rolls over the ball, as a real foot
                    # does (a foot kept flat to the end locks the leg straight and the knee snaps as it lifts)
                    q = max(0.0, (u - heel_off * stance) / ((1 - heel_off) * stance))
                    h = 1 - smoother(min(1.0, u / (strike_end * stance)))   # 1 at heel strike, 0 once flat
                    if q > 0:
                        pitch, ank = roll * smoother(q), rolled(flat, roll * smoother(q))
                    else:
                        pitch, ank = -strike * h, struck(flat, strike * h)
                    planted[s], swinging[s] = q <= 0.0 and (h <= 0.0 or not strike), False
                else:
                    w = (u - stance) / (1 - stance)
                    a0 = -v * (k + stance / 2 - off) * T
                    a1 = -v * (k + 1 + stance / 2 - off) * T
                    # a swing that leaves the rolled foot and meets the ground at rest (no jump in velocity or
                    # acceleration), as a real foot does: otherwise the test capture itself pops
                    e = smoother(w)
                    lift = 64 * (w * (1 - w)) ** 3
                    flat0 = np.array([x, a0, rp[f"{nm}_ankle"][2]])
                    flat1 = np.array([x, a1, rp[f"{nm}_ankle"][2]])
                    # ... and arrives with the toes up, on the heel strike's first pose
                    ank = (np.array([x, a0 + (a1 - a0) * e, rp[f"{nm}_ankle"][2] + step_h * lift])
                           + (rolled(flat0, roll) - flat0) * (1 - e) + (struck(flat1, strike) - flat1) * e)
                    pitch = roll * (1 - e) - strike * e
                    planted[s], swinging[s] = False, True
                r_f = rot_axis([1, 0, 0], pitch)
                hip = _pt(hips_inv, rig.head[f"{s} Thigh 1"])
                l1, l2 = rig.len[s, "thigh"], rig.len[s, "shin"]
                d = ank - hip
                dl = min(np.linalg.norm(d), 0.999 * (l1 + l2))
                ua = _unit(d)
                ank = hip + ua * dl
                fwd = r_f @ np.array([0, -1.0, 0])
                b = _unit(fwd - np.dot(fwd, ua) * ua)
                aa = (l1 * l1 - l2 * l2 + dl * dl) / (2 * dl)
                knee = hip + ua * aa + b * math.sqrt(max(l1 * l1 - aa * aa, 0))
                a_rest = rig.head[f"{s} Foot 1"]
                pts.update({f"{nm}_hip": hip, f"{nm}_knee": knee, f"{nm}_ankle": ank,
                            f"{nm}_heel": ank + r_f @ (rig.head[f"{s} Foot End"] - a_rest),
                            f"{nm}_foot_index": ank + r_f @ (rig.head[f"{s} Toe 1"] - a_rest)})
                sh = _pt(chest_inv, rig.head[f"{s} UpperArm 1"])
                swing = math.radians(18) * math.sin(ph + (math.pi if s == "L" else 0))
                abd = math.radians(8) * (1 if s == "L" else -1)
                d1 = rot_axis([1, 0, 0], swing) @ rot_axis([0, 1, 0], -abd) @ np.array([0, 0, -1.0])
                d2 = rot_axis([1, 0, 0], swing + math.radians(25 + 10 * math.sin(ph))) @ np.array([0, 0, -1.0])
                elbow = sh + rig.len[s, "upper"] * d1
                wrist = elbow + rig.len[s, "fore"] * d2
                fore_rest = rig.head[f"{s} Hand 1"] - rig.head[f"{s} Forearm 1"]
                r_hand = _rot_between(fore_rest, d2)
                w_rest = rig.head[f"{s} Hand 1"]
                pts.update({f"{nm}_shoulder": sh, f"{nm}_elbow": elbow, f"{nm}_wrist": wrist,
                            **{f"{nm}_{p}": wrist + r_hand @ (rp[f"{nm}_{p}"] - w_rest) for p in ("index", "pinky", "thumb")}})
                truth["ankle"][s].append(ank)
                truth["wrist"][s].append(wrist)
                truth["knee"][s].append(knee)
                truth["hip"][s].append(hip)
        for s in SIDES:
            truth["planted"][s].append(planted[s])
            truth["swing"][s].append(swinging[s])
        hm = (pts["left_hip"] + pts["right_hip"]) / 2
        truth["hips"].append(hips_pos)
        rel = {k: p - hm for k, p in pts.items()}
        # the performer's own proportions: each chain scaled from its root, directions kept
        perf = {}
        for k, p in rel.items():
            perf[k] = p * sc["torso"]
        for s in SIDES:
            nm = _SIDE[s]
            for chain, names in (("leg", ["hip", "knee", "ankle"]), ("arm", ["shoulder", "elbow", "wrist"])):
                prev_src, prev_dst = rel[f"{nm}_{names[0]}"], perf[f"{nm}_{names[0]}"]
                for nmj in names[1:]:
                    src = rel[f"{nm}_{nmj}"]
                    dst = prev_dst + (src - prev_src) * sc[chain]
                    perf[f"{nm}_{nmj}"] = dst
                    prev_src, prev_dst = src, dst
                end = names[-1]
                kids = ["heel", "foot_index"] if chain == "leg" else ["index", "pinky", "thumb"]
                for kd in kids:
                    perf[f"{nm}_{kd}"] = perf[f"{nm}_{end}"] + (rel[f"{nm}_{kd}"] - rel[f"{nm}_{end}"]) * sc[chain]
        wp = []
        for j, name in enumerate(LANDMARKS):
            p = perf[name] * sc["all"]
            if noise:
                p = p + rng.normal(0, noise, 3)
            vis = 0.99
            if hide and name in hide and hide[name][0] <= i <= hide[name][1]:
                vis, p = 0.05, p + rng.normal(0, 0.3, 3)
            mp = _MP_TO_RIG.T @ p
            wp.append({"x": float(mp[0]), "y": float(mp[1]), "z": float(mp[2]), "visibility": vis, "presence": 0.99})
        frames.append({"time": round(i / fps, 6), "pose": [{"x": 0.5, "y": 0.5, "z": 0.0, "visibility": w["visibility"],
                                                            "presence": 0.99} for w in wp],
                       "world_pose": wp, "face": {}})
    for k in ("hips",):
        truth[k] = np.array(truth[k])
    for s in SIDES:
        for k in ("ankle", "wrist", "knee", "hip", "planted", "swing"):
            truth[k][s] = np.array(truth[k][s])
    cap = {"schema_version": 1, "source": f"synthetic {kind}", "fps": fps, "backend": "synthetic", "metadata": {},
           "frames": frames}
    return cap, truth



def synthetic_hand_on_belly(skeleton: dict, seconds: float = 5.0, fps: float = 30.0, hold: tuple = (60, 95),
                            ease: int = 45, inside: float = 0.04) -> dict:
    """A still performer (the rest pose) who brings the left hand to the belly and back, held over ``hold`` (captured
    frames), easing for ``ease`` frames either side. Their arm points where it would rest on their own, slimmer belly:
    on the rig, along the same directions with the rig's own arm, the wrist lands ``inside`` (m) under the surface of
    its belly as the skeleton sizes it (``body_capsules``; a real mesh's belly can be slimmer). For tests of keeping
    the hands off the body."""
    cap, _ = synthetic_capture(skeleton, "tpose", seconds=seconds, fps=fps)
    rig = _Rig(skeleton)
    rp = rig.rest_points()
    hm = (rp["left_hip"] + rp["right_hip"]) / 2
    sh, l1, l2 = rp["left_shoulder"], rig.len["L", "upper"], rig.len["L", "fore"]
    belly = body_capsules(rig)[0]["half_depth"]               # the lower torso's front, from the skeleton
    target = np.array([0.04, inside - belly, 0.95])           # in front of the spine (-Y), under the belly's surface
    elbow = _two_bone(sh, sh + np.array([0.08, 0.06, -0.1]), target, l1, l2)      # the elbow out and back
    d1, d2 = _unit(elbow - sh), _unit(target - elbow)
    perf = {"left_elbow": sh + 0.85 * l1 * d1}
    perf["left_wrist"] = perf["left_elbow"] + 0.85 * l2 * d2
    smooth = lambda t: t * t * t * (t * (6 * t - 15) + 10)
    for i, fr in enumerate(cap["frames"]):
        w = smooth(min(1.0, max(0.0, (i - (hold[0] - ease)) / ease))) * smooth(min(1.0, max(0.0, ((hold[1] + ease) - i) / ease)))
        if w <= 0:
            continue
        for name in ("left_elbow", "left_wrist", "left_index", "left_pinky", "left_thumb"):
            key = name if name in perf else "left_wrist"
            moved = perf[key] + (rp[name] - rp[key] if key != name else 0)
            mp = _MP_TO_RIG.T @ ((1 - w) * rp[name] + w * moved - hm)
            fr["world_pose"][LM[name]].update(x=float(mp[0]), y=float(mp[1]), z=float(mp[2]))
    cap["source"] = "synthetic hand on the belly"
    return cap

def _rot_between(a, b):
    a, b = _unit(np.asarray(a, float)), _unit(np.asarray(b, float))
    v, c = np.cross(a, b), float(np.dot(a, b))
    if c < -0.999999:
        axis = _unit(np.cross(a, [1.0, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1.0, 0]))
        return rot_axis(axis, math.pi)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1 + c)
