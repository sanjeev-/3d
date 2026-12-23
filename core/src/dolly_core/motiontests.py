"""Motion tests for a character's review (VISION.md, Characters: "short motion tests (walk, turn, talk)"). The base
models come with a walk; these add a turn in place and a talk test on the same rig controls, as new actions next to
the walk (never replacing it), proposed as a change for the filmmaker to approve.

    tests = motion_tests(rig_skeleton(), fps=24)      # {"turn": {...}, "talk": {...}}

Each test is a body plan for ``blender/motion_tests.py`` (the same controls the walk keys, in the format
``dolly_core.retarget`` makes: it is built by forward kinematics on the rig's own skeleton and transferred with the
retarget, so planted feet stay locked and nothing pops) plus, for the talk, ARKit face channels (jaw and mouth from the
lip sync of a fixed line, brows on the stressed words, blinks). Both get eyes that live (``dolly_core.eyes``: blinks
and small eye movements, the eyes leading the head's turns), so neither stares. They are neutral, conventional tests,
the same for every character, for judging the rig and the model, not a performance.

- **turn**: standing, a 180° turn to the left over about 2 s in four steps (left, right, left, right), the weight
  shifting onto the standing foot before each step, the head leading the turn and the hips following.
- **talk**: standing, the review's talk line (no audio): the head nods on the stressed words and drifts, the chest
  breathes, the right hand beats and the left hand joins once, the weight shifts once; the face speaks the line.
"""
from __future__ import annotations

import math

import numpy as np

from . import eyes as eyes_
from . import retarget as rt
from .performance import lipsync_channels

TALK_LINE = "Every step of him, almost every minute. Photos, some video. A complete report."
TESTS = {
    "turn": {"label": "Turn in place", "action": "turn in place — motion test",
             "about": "a 180° turn to the left over about 2 s, weight shifting foot to foot"},
    "talk": {"label": "Talk", "action": "talk — motion test",
             "about": "standing, head, brows, jaw and hands moving as the character speaks a line (no audio)"},
}
FACE_SUFFIX = " (face)"            # the talk's face keys: an action on the face meshes' shape keys, named after the body's


def action_names(rig_name: str = "Zen") -> dict:
    """The test actions' names in a file: "Zen • turn in place — motion test", ... (the walk is "Zen • forward walk")."""
    return {k: f"{rig_name} • {v['action']}" for k, v in TESTS.items()}


def talk_words(start: float = 0.3) -> list[dict]:
    """The talk line's words with neutral timings (as the review's talking close-up uses)."""
    words, t = [], start
    for w in TALK_LINE.split():
        d = 0.12 + 0.055 * len(w.strip(".,"))
        words.append({"text": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d + (0.28 if w.endswith((",", ".")) else 0.06)
    return words


def _smoother(q):
    q = min(1.0, max(0.0, q))
    return q * q * q * (q * (6 * q - 15) + 10)


def _bump(t, a, b):
    """0 outside [a, b], rising smoothly to 1 in the middle (no jumps in velocity or acceleration)."""
    if t <= a or t >= b:
        return 0.0
    w = (t - a) / (b - a)
    return 64 * (w * (1 - w)) ** 3


def _rz(a):
    return rt.rot_axis([0, 0, 1.0], a)


# ---------- forward kinematics -> a capture (MediaPipe's landmarks, as marionette/mocap.py writes them) ----------
class _Poser:
    def __init__(self, skeleton: dict):
        self.rig = rt._Rig(skeleton)
        self.rp = self.rig.rest_points()
        self.R = self.rig.rest

    def landmarks(self, pose: dict) -> list[dict]:
        """pose: hips (position), pelvis/chest/head (rotations), and per side "L"/"R": ankle (target position),
        foot (rotation), upper/fore (unit directions of the upper arm and forearm), yaw (the arm's facing)."""
        rig, rp, R = self.rig, self.rp, self.R
        H, S2, S3, N, HD = rt.HIPS, rt.SPINE2, rt.SPINE3, rt.NECK, rt.HEAD
        r_p, r_c, r_h = pose["pelvis"], pose["chest"], pose["head"]
        M = {H: rt._m4(r_p @ R[H][:3, :3], np.asarray(pose["hips"], float))}
        M[rt.SPINE1] = M[H] @ rig.parent_rest_chain(rt.SPINE1)
        wr = {S2: rt._slerp_m(r_p, r_c, 0.5), S3: r_c, N: rt._slerp_m(r_c, r_h, 0.5), HD: r_h}
        for b in (S2, S3, N, HD):
            at = M[rig.bones[b]["parent"]] @ rig.parent_rest_chain(b)
            M[b] = rt._m4(wr[b] @ R[b][:3, :3], at[:3, 3])
        hips_inv, chest_inv = M[H] @ np.linalg.inv(R[H]), M[S3] @ np.linalg.inv(R[S3])
        head_inv = M[HD] @ np.linalg.inv(R[HD])
        pts = {k: rt._pt(head_inv, rp[k]) for k in rt._HEAD_POINTS}
        for s in rt.SIDES:
            nm, p = rt._SIDE[s], pose[s]
            hip = rt._pt(hips_inv, rig.head[f"{s} Thigh 1"])
            l1, l2 = rig.len[s, "thigh"], rig.len[s, "shin"]
            d = np.asarray(p["ankle"], float) - hip
            dl = min(np.linalg.norm(d), 0.999 * (l1 + l2))
            ua = rt._unit(d)
            ank = hip + ua * dl
            r_f = p["foot"]
            fwd = r_f @ np.array([0, -1.0, 0])
            bend = rt._unit(fwd - np.dot(fwd, ua) * ua)
            aa = (l1 * l1 - l2 * l2 + dl * dl) / (2 * dl)
            knee = hip + ua * aa + bend * math.sqrt(max(l1 * l1 - aa * aa, 0))
            a_rest = rig.head[f"{s} Foot 1"]
            pts.update({f"{nm}_hip": hip, f"{nm}_knee": knee, f"{nm}_ankle": ank,
                        f"{nm}_heel": ank + r_f @ (rig.head[f"{s} Foot End"] - a_rest),
                        f"{nm}_foot_index": ank + r_f @ (rig.head[f"{s} Toe 1"] - a_rest)})
            sh = rt._pt(chest_inv, rig.head[f"{s} UpperArm 1"])
            elbow = sh + rig.len[s, "upper"] * rt._unit(p["upper"])
            d2 = rt._unit(p["fore"])
            wrist = elbow + rig.len[s, "fore"] * d2
            fore_rest = rig.head[f"{s} Hand 1"] - rig.head[f"{s} Forearm 1"]
            yaw = _rz(p.get("yaw", 0.0))
            r_hand = yaw @ rt._rot_between(fore_rest, yaw.T @ d2)          # the hand turns with the body
            w_rest = rig.head[f"{s} Hand 1"]
            pts.update({f"{nm}_shoulder": sh, f"{nm}_elbow": elbow, f"{nm}_wrist": wrist,
                        **{f"{nm}_{q}": wrist + r_hand @ (rp[f"{nm}_{q}"] - w_rest) for q in ("index", "pinky", "thumb")}})
        hm = (pts["left_hip"] + pts["right_hip"]) / 2
        out = []
        for name in rt.LANDMARKS:
            mp = rt._MP_TO_RIG.T @ (pts[name] - hm)
            out.append({"x": float(mp[0]), "y": float(mp[1]), "z": float(mp[2]), "visibility": 0.99, "presence": 0.99})
        return out

    def capture(self, poses: list[dict], fps: float, source: str) -> dict:
        frames = []
        for i, pose in enumerate(poses):
            wp = self.landmarks(pose)
            frames.append({"time": round(i / fps, 6), "world_pose": wp, "face": {},
                           "pose": [{"x": 0.5, "y": 0.5, "z": 0.0, "visibility": 0.99, "presence": 0.99} for _ in wp]})
        return {"schema_version": 1, "source": source, "fps": fps, "backend": "synthetic", "metadata": {}, "frames": frames}

    def stand(self, s: str, yaw: float = 0.0) -> np.ndarray:
        """Where a foot stands at rest, turned about the body's centre by yaw."""
        x = 0.1 if s == "L" else -0.1
        return _rz(yaw) @ np.array([x, 0.0, self.rp[f"{rt._SIDE[s]}_ankle"][2]])

    def arm(self, s: str, yaw: float, fwd_upper: float, fwd_fore: float, out: float = 8.0, swing_in: float = 0.0) -> dict:
        """Arm directions: degrees forward of hanging for the upper arm and forearm, out from the body (abduction),
        and across the body (the forearm turned in towards the middle), all turned with the body's yaw."""
        sign = 1 if s == "L" else -1
        Y = _rz(yaw)
        d1 = Y @ rt.rot_axis([1, 0, 0], -math.radians(fwd_upper)) @ rt.rot_axis([0, 1, 0], -math.radians(out) * sign) @ np.array([0, 0, -1.0])
        d2 = Y @ rt.rot_axis([0, 0, 1], -math.radians(swing_in) * sign) @ rt.rot_axis([1, 0, 0], -math.radians(fwd_fore)) @ np.array([0, 0, -1.0])
        return {"upper": d1, "fore": d2, "yaw": yaw}


# ---------- the tests ----------
def turn_capture(skeleton: dict, fps: float = 30.0) -> tuple[dict, dict]:
    """A 180° turn in place to the left (counter-clockwise from above), and the truth it came from."""
    P = _Poser(skeleton)
    hip_h = float(P.R[rt.HIPS][2, 3]) - 0.012          # soft knees: a standing actor never locks them
    # (side, start, end, from angle, to angle): four steps, each foot twice, the leading (left) foot first
    # (with both feet down for a moment between steps, as people do)
    steps = [("L", 0.40, 0.80, 0.0, math.radians(60)), ("R", 0.90, 1.30, 0.0, math.radians(120)),
             ("L", 1.40, 1.80, math.radians(60), math.pi), ("R", 1.90, 2.30, math.radians(120), math.pi)]
    t_turn0, t_turn1, seconds = 0.35, 2.35, 3.0
    n = int(round(seconds * fps))
    poses, truth = [], {"yaw": [], "planted": {s: [] for s in rt.SIDES}}
    for i in range(n):
        t = i / fps
        yaw = lambda dt=0.0: math.pi * _smoother((t + dt - t_turn0) / (t_turn1 - t_turn0))
        body = yaw()
        # weight: onto the standing foot a little before each step lifts, back to the middle at the end
        weight, dip = 0.0, 0.0
        for side, a, b, _, _ in steps:
            stand = -1.0 if side == "L" else 1.0             # +1: on the left foot
            weight += stand * _bump(t, a - 0.22, b + 0.05)
            dip += _bump(t, a, b)
        side_x = _rz(body) @ np.array([1.0, 0, 0])
        hips = np.array([0, 0, hip_h - 0.012 * dip]) + 0.035 * weight * side_x
        pelvis = _rz(body) @ rt.rot_axis([0, 1, 0], -math.radians(3) * weight)
        chest = _rz(yaw(0.07)) @ rt.rot_axis([0, 1, 0], math.radians(1.5) * weight)
        head = _rz(yaw(0.16)) @ rt.rot_axis([1, 0, 0], math.radians(4) * dip)       # leads, glancing at the floor
        pose = {"hips": hips, "pelvis": pelvis, "chest": chest, "head": head}
        for s in rt.SIDES:
            ang, lift, planted = None, 0.0, True
            mine = [st for st in steps if st[0] == s]
            for _, a, b, fa, fb in mine:
                if t < a:
                    ang = fa if ang is None else ang
                    break
                if t <= b:
                    w = (t - a) / (b - a)
                    ang, lift, planted = fa + (fb - fa) * _smoother(w), 0.05 * 64 * (w * (1 - w)) ** 3, w in (0.0, 1.0)
                    break
                ang = fb
            ang = 0.0 if ang is None else ang
            ankle = P.stand(s, ang) + np.array([0, 0, lift])
            foot = _rz(ang) @ rt.rot_axis([1, 0, 0], math.radians(6) * lift / 0.05)    # toes down a little in the air
            sw = 4.0 * math.sin(math.pi * _smoother((t - t_turn0) / (t_turn1 - t_turn0)))  # arms swing out with the turn
            pose[s] = {"ankle": ankle, "foot": foot, **P.arm(s, yaw(0.07), 4.0 + sw, 14.0 + sw, out=8.0 + sw)}
            truth["planted"][s].append(planted)
        truth["yaw"].append(body)
        poses.append(pose)
    truth = {"yaw": np.array(truth["yaw"]), "planted": {s: np.array(v) for s, v in truth["planted"].items()}, "fps": fps}
    return P.capture(poses, fps, "motion test: turn in place"), truth


def talk_capture(skeleton: dict, fps: float = 30.0) -> tuple[dict, dict]:
    """Standing, speaking the talk line: beats on the stressed words (head nods, the right hand), breathing, a weight
    shift; the feet stay planted."""
    P = _Poser(skeleton)
    hip_h = float(P.R[rt.HIPS][2, 3]) - 0.012
    words = talk_words()
    end = words[-1]["end"] + 0.6
    stress = [w["start"] for w in words if w["text"].strip(".,").lower() in ("every", "minute", "photos", "video", "complete", "report")]
    n = int(round(end * fps))
    poses, yaw = [], []
    for i in range(n):
        t = i / fps
        weight = 0.8 * _smoother((t - 1.2) / 0.8) * (1 - _smoother((t - 3.6) / 0.8))     # onto the left foot and back
        beat = sum(_bump(t, s0 - 0.08, s0 + 0.32) for s0 in stress)
        breath = math.sin(2 * math.pi * t / 3.6)
        lean = math.radians(2.0) * beat + math.radians(1.0) * breath
        hips = np.array([0.03 * weight, 0.0, hip_h])
        pelvis = rt.rot_axis([0, 1, 0], -math.radians(2.5) * weight)
        chest = rt.rot_axis([1, 0, 0], -lean) @ rt.rot_axis([0, 0, 1], math.radians(4) * math.sin(2 * math.pi * t / 5.0))
        yaw.append(9 * math.sin(2 * math.pi * t / 4.4 + 0.6) + 4 * math.sin(2 * math.pi * t / 5.0))
        head = (rt.rot_axis([0, 0, 1], math.radians(9) * math.sin(2 * math.pi * t / 4.4 + 0.6))
                @ rt.rot_axis([0, 1, 0], math.radians(4) * math.sin(2 * math.pi * t / 6.1))
                @ rt.rot_axis([1, 0, 0], -math.radians(7) * beat))                    # nods on the stresses
        pose = {"hips": hips, "pelvis": pelvis, "chest": chest, "head": head}
        r_up = 24 + 12 * beat + 10 * _smoother((t - 0.25) / 0.5)                    # the right hand comes up and beats
        l_join = _bump(t, 2.3, 3.7)                                                  # the left joins once ("Photos ...")
        for s in rt.SIDES:
            foot = np.eye(3)
            ankle = P.stand(s)
            if s == "R":
                arm = P.arm(s, 0.0, r_up, 78 + 22 * beat, out=10.0, swing_in=24)
            else:
                arm = P.arm(s, 0.0, 6 + 16 * l_join, 16 + 52 * l_join, out=9.0, swing_in=20 * l_join)
            pose[s] = {"ankle": ankle, "foot": foot, **arm}
        poses.append(pose)
    return P.capture(poses, fps, "motion test: talk"), {"stress": stress, "words": words, "fps": fps, "yaw": np.radians(yaw)}


def talk_face(fps: float, frames: int) -> dict:
    """ARKit face channels for the talk test: the line's lip sync, brows raised on the stressed words, two blinks."""
    words = talk_words()
    nf, ch = lipsync_channels(words, fps)
    pad = lambda v: (list(v) + [0.0] * frames)[:frames]
    ch = {k: pad(v) for k, v in ch.items()}
    stressed = [w for w in words if w["text"].strip(".,").lower() in ("every", "complete")]
    brow = [round(0.45 * max([_bump(i / fps, w["start"] - 0.1, w["end"] + 0.25) for w in stressed] + [0.0]), 4) for i in range(frames)]
    ch["browInnerUp"] = brow
    ch["browOuterUpLeft"] = [round(0.8 * b, 4) for b in brow]
    ch["browOuterUpRight"] = [round(0.8 * b, 4) for b in brow]

    def blink(t, at):                    # fast close (80 ms), a short hold, slower open (150 ms)
        if t < at or t > at + 0.27:
            return 0.0
        if t < at + 0.08:
            return _smoother((t - at) / 0.08)
        if t < at + 0.12:
            return 1.0
        return 1.0 - _smoother((t - at - 0.12) / 0.15)
    times = [1.15, words[6]["end"] + 0.05, frames / fps - 0.5]
    bl = [round(max(blink(i / fps, a) for a in times), 4) for i in range(frames)]
    ch["eyeBlinkLeft"], ch["eyeBlinkRight"] = bl, list(bl)
    return ch


def motion_tests(skeleton: dict, fps: float = 24.0, rig_name: str = "Zen") -> dict:
    """The turn and the talk as plans for blender/motion_tests.py: {test: {"action", "label", "about", "body": plan,
    "face": channels | None}}. Raises ValueError if a test can't be transferred to this skeleton."""
    names = action_names(rig_name)
    out = {}
    for key, make in (("turn", turn_capture), ("talk", talk_capture)):
        cap, truth = make(skeleton, 30.0)
        plan = rt.retarget(cap, skeleton, fps=fps)
        n = plan["frames"]
        face = talk_face(fps, n) if key == "talk" else {}
        # eyes that live: the same layer Dolly proposes for shots, with the head's yaw (degrees) at the test's rate
        t30 = np.arange(len(truth["yaw"])) / 30.0
        head_yaw = np.degrees(np.interp(np.arange(n) / fps, t30, truth["yaw"])).tolist()
        layer = eyes_.eye_layer({"frames": n, "face": face, "head_yaw": head_yaw}, fps=fps, seed=11)
        for k, v in layer["channels"].items():
            base = face.get(k, [0.0] * n)
            face[k] = [round(min(1.0, a + b), 4) for a, b in zip(base, v)]
        out[key] = {"action": names[key], "label": TESTS[key]["label"], "about": TESTS[key]["about"],
                    "frames": plan["frames"], "body": plan, "face": face, "summary": rt.summary(plan)}
    return out
