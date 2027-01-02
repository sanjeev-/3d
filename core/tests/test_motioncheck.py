"""Motion check: foot slide, pops, flipped knees and hips travel, on a synthetic walk with faults put in."""
import math

import numpy as np
import pytest

from dolly_core import motioncheck as mc

THIGH = SHIN = 0.45


def _knee(hip, ankle, forward=1.0):
    """Two-bone IK in the walking (Y-Z) plane, the knee bending towards +Y (forward) or -Y."""
    d = ankle - hip
    L = min(np.linalg.norm(d), THIGH + SHIN - 1e-6)
    a = math.acos((THIGH ** 2 + L ** 2 - SHIN ** 2) / (2 * THIGH * L))
    u = d / np.linalg.norm(d)
    perp = np.array([0.0, -u[2], u[1]]) * forward          # +Y side of the hip-ankle line when walking forward
    if perp[1] * forward < 0:
        perp = -perp
    return hip + THIGH * (math.cos(a) * u + math.sin(a) * perp)


def walk(seconds=3.0, fps=24.0, speed=1.0, cycle=1.0):
    """A clean walk along +Y: each foot planted for 60% of the cycle, swung forward for the rest."""
    n = int(seconds * fps)
    J = {k: [] for k in ["hips"] + [f"{s} {p}" for s in "LR" for p in ("hip", "knee", "ankle", "toe", "shoulder", "elbow", "wrist")]}
    stride = speed * cycle
    for f in range(n):
        t = f / fps
        hy = speed * t
        hips = np.array([0.0, hy, 0.86 + 0.02 * math.cos(4 * math.pi * t / cycle)])
        J["hips"].append(hips.tolist())
        for s, x, phase in (("L", 0.1, 0.0), ("R", -0.1, 0.5)):
            c = (t / cycle + phase) % 1.0
            k = math.floor(t / cycle + phase)
            if c < 0.6:                                     # planted where the step landed
                y, z = k * stride + 0.3 - phase * stride, 0.08
            else:                                           # swing to the next plant
                w = (c - 0.6) / 0.4
                y0, y1 = k * stride + 0.3 - phase * stride, (k + 1) * stride + 0.3 - phase * stride
                y = y0 + (y1 - y0) * (0.5 - 0.5 * math.cos(math.pi * w))
                z = 0.08 + 0.1 * math.sin(math.pi * w) ** 2
            ankle = np.array([x, y, z])
            hip = hips + np.array([x, 0, 0])
            J[f"{s} hip"].append(hip.tolist())
            J[f"{s} ankle"].append(ankle.tolist())
            J[f"{s} toe"].append((ankle + [0, 0.15, -0.05]).tolist())
            J[f"{s} knee"].append(_knee(hip, ankle).tolist())
            sh = hips + np.array([x * 1.8, 0, 0.5])
            sw = 0.2 * math.sin(2 * math.pi * (t / cycle + phase + 0.5))
            J[f"{s} shoulder"].append(sh.tolist())
            J[f"{s} elbow"].append((sh + [0, sw * 0.5, -0.28]).tolist())
            J[f"{s} wrist"].append((sh + [0, sw + 0.08, -0.52]).tolist())
    return {"fps": fps, "first": 1, "joints": J}


def test_a_clean_walk_has_no_issues():
    r = mc.check(walk())
    assert r["issues"] == [] and r["ok"], r["issues"]
    for s in "LR":
        assert len(r["feet"][s]["contacts"]) >= 3 and r["feet"][s]["max_slide_mm"] < 0.5
    assert r["hips"]["speed_m_s"] == pytest.approx(1.0, abs=0.05) and r["hips"]["bob_cm"] == pytest.approx(4, abs=0.5)
    assert r["ik_flips"] == [] and r["summary"].startswith("No foot slide")
    assert 80 < r["joints"]["L knee"]["min_deg"] < r["joints"]["L knee"]["max_deg"] <= 180


def test_a_clean_walk_at_48_fps_has_no_pops():
    assert mc.check(walk(fps=48))["issues"] == []


def _planted(r, s):
    a, b = r["feet"][s]["contacts"][1]
    return a, b


def test_a_planted_foot_that_slides_is_named_with_mm_and_frame():
    smp = walk()
    a, b = _planted(mc.check(smp), "L")
    for f in range(a, len(smp["joints"]["L ankle"]) + 1):     # drift 14 mm forward over the plant (and stay there)
        dy = 0.014 * min(1.0, (f - a) / (b - a))
        for part in ("ankle", "toe"):
            smp["joints"][f"L {part}"][f - 1][1] += dy
    r = mc.check(smp)
    slide = [i for i in r["issues"] if i["kind"] == "foot_slide"]
    assert len(slide) == 1 and slide[0]["joint"] == "L foot" and slide[0]["value"] == pytest.approx(14, abs=1)
    assert slide[0]["frame"] == b and slide[0]["text"].startswith(f"left foot slides 14 mm at frame {b}")
    assert r["feet"]["R"]["slides"] == [] and not r["ok"]


def test_a_knee_pop_and_a_hand_jump_are_found_at_their_frame():
    smp = walk()
    smp["joints"]["R knee"][30][1] += 0.06          # frame 31: the knee snaps forward for one frame
    smp["joints"]["L wrist"][50][2] += 0.08         # frame 51: the hand jumps
    r = mc.check(smp)
    pops = [i for i in r["issues"] if i["kind"] == "joint_pop"]
    assert any(i["joint"] == "R knee" and i["frame"] == 31 for i in pops)
    assert 31 in r["joints"]["R knee"]["pops"]
    assert any(i["kind"] == "position_pop" and i["joint"] == "L wrist" and i["frame"] == 51 for i in r["issues"])


def test_a_knee_bending_backwards_is_a_flip():
    smp = walk()
    J = smp["joints"]
    for f in range(20, 26):                         # frames 21-26: the left knee solved the wrong way
        J["L knee"][f] = _knee(np.array(J["L hip"][f]), np.array(J["L ankle"][f]), forward=-1.0).tolist()
    r = mc.check(smp)
    flips = r["ik_flips"]
    assert flips and flips[0]["joint"] == "L knee" and flips[0]["frames"][0] <= 21 and flips[0]["frames"][1] >= 26
    assert r["issues"][0]["kind"] == "ik_flip" and r["issues"][0]["severity"] == "high"
    assert "left knee bends backwards" in r["summary"]


def test_a_foot_rolling_heel_to_toe_is_not_a_slide():
    smp = walk()
    a, b = _planted(mc.check(smp), "R")
    m = (a + b) // 2
    for f in range(m, b + 1):                       # heel lifts and moves forward around the planted ball
        k = (f - m) / max(1, b - m)
        ank = np.array(smp["joints"]["R toe"][f - 1]) + [0, -0.15 * math.cos(k * 0.8), 0.05 + 0.15 * math.sin(k * 0.8)]
        smp["joints"]["R ankle"][f - 1] = ank.tolist()
        smp["joints"]["R knee"][f - 1] = _knee(np.array(smp["joints"]["R hip"][f - 1]), ank).tolist()
    r = mc.check(smp)
    assert r["feet"]["R"]["slides"] == [] and not [i for i in r["issues"] if i["kind"] == "foot_slide"]


def test_short_or_empty_samples_are_skipped():
    r = mc.check({"fps": 24, "first": 5, "joints": {"hips": [[0, 0, 1], [0, 0, 1]]}})
    assert r["skipped"] and r["summary"].startswith("Motion check skipped")


def test_compact_keeps_the_top_issues():
    smp = walk()
    for f in range(10, 70, 6):
        smp["joints"]["hips"][f][2] += 0.1
    r = mc.check(smp)
    c = mc.compact(r, limit=2)
    assert len(c["issues"]) == 2 and c["issue_count"] == len(r["issues"]) > 2 and "summary" in c


def test_angle_between():
    assert mc.angle_between([1, 0, 0], [0, 0, 0], [0, 1, 0]) == pytest.approx(90)


def test_a_foot_that_skates_all_through_its_plant_is_a_slide():
    smp = walk()
    J = smp["joints"]
    n = len(J["L ankle"])
    for f in range(n):                              # the whole body drifts 22 mm a frame (a rig object travelling on top)
        for k in J:
            J[k][f][1] -= 0.022 * f
    r = mc.check(smp)
    slide = [i for i in r["issues"] if i["kind"] == "foot_slide"]
    assert {i["joint"] for i in slide} == {"L foot", "R foot"} and all(i["severity"] == "high" for i in slide)
    assert r["feet"]["L"]["max_slide_mm"] > 250 and len(r["feet"]["L"]["contacts"]) >= 3


# ---------- hands inside the body ----------
def _with_body(samples):
    """The walk's torso and thighs as the Blender sampler gives them: chest and neck joints and capsule sizes."""
    J = samples["joints"]
    hips = np.array(J["hips"])
    J["chest"] = (hips + [0, 0, 0.33]).tolist()
    J["neck"] = (hips + [0, 0, 0.48]).tolist()
    samples["body"] = [
        {"part": "torso", "from": "hips", "to": "chest", "across": ["R hip", "L hip"], "half_width": 0.16, "half_depth": 0.11},
        {"part": "torso", "from": "chest", "to": "neck", "across": ["R shoulder", "L shoulder"], "half_width": 0.17, "half_depth": 0.12},
        {"part": "L thigh", "from": "L hip", "to": "L knee", "across": None, "half_width": 0.075, "half_depth": 0.075},
        {"part": "R thigh", "from": "R hip", "to": "R knee", "across": None, "half_width": 0.075, "half_depth": 0.075},
    ]
    return samples


def _hand_at(samples, side, frames, where):
    for k in ("wrist", "index"):
        pts = samples["joints"].setdefault(f"{side} {k}", [list(p) for p in samples["joints"][f"{side} wrist"]])
        for i in frames:
            pts[i] = list(where(i))


def test_hands_swinging_at_the_sides_are_clear_of_the_body():
    r = mc.check(_with_body(walk()), stiff_deg=dict(mc.DEFAULTS["stiff_deg"], spine=0.0))   # its spine is rigid
    assert r["issues"] == [] and r["hands_in_body"] == []
    assert "hands clear of the body" in r["summary"]
    assert "hands_in_body" not in mc.check(walk())                  # no body parts measured: not checked


def test_a_hand_through_the_torso_is_named_with_its_frames():
    s = _with_body(walk())
    hips = np.array(s["joints"]["hips"])
    _hand_at(s, "L", range(39, 52), lambda i: hips[i] + [0.03, 0.02, 0.2])      # in the belly, 13 frames
    r = mc.check(s)
    hits = [i for i in r["issues"] if i["kind"] == "hand_in_body"]
    assert len(hits) == 1, r["issues"]
    h = hits[0]
    assert h["joint"] == "L wrist" and h["frames"] == [40, 52] and h["frame"] == 40
    assert h["text"].startswith("left hand inside the torso, frames 40–52") and h["severity"] == "high"
    assert 60 < h["value"] < 110                                                  # mm deep (an 11 cm deep torso)
    assert r["hands_in_body"] == [{"hand": "L", "part": "torso", "frames": [40, 52], "depth_mm": h["value"]}]
    assert "hand inside the body" in r["summary"]
    assert mc.compact(r)["hands_in_body"] == r["hands_in_body"]


def test_a_fingertip_in_a_thigh_counts_and_a_one_frame_graze_doesnt():
    s = _with_body(walk())
    knee, hip = np.array(s["joints"]["R knee"]), np.array(s["joints"]["R hip"])
    mid = lambda i: (hip[i] + knee[i]) / 2
    s["joints"]["L index"] = [list(p) for p in s["joints"]["L wrist"]]
    for i in range(20, 26):                                                         # the left fingertips in the right thigh
        s["joints"]["L index"][i] = list(mid(i) + [0.02, 0, 0])
    s["joints"]["R wrist"][60] = list(mid(60))                                      # one frame: a graze
    r = mc.check(s)
    hits = [i for i in r["issues"] if i["kind"] == "hand_in_body"]
    assert [(i["joint"], i["frames"]) for i in hits] == [("L wrist", [21, 26])]
    assert "inside the right thigh" in hits[0]["text"]


def test_a_hand_resting_on_the_body_isnt_inside_it():
    s = _with_body(walk())
    knee, hip = np.array(s["joints"]["L knee"]), np.array(s["joints"]["L hip"])
    hips = np.array(s["joints"]["hips"])
    # on the front of the thigh (the wrist a hand's thickness off it) and on the belly (fingertips at the skin)
    _hand_at(s, "L", range(10, 40), lambda i: (hip[i] + knee[i]) / 2 + [0, 0.075 + 0.03, 0])
    s["joints"]["R index"] = [list(p) for p in s["joints"]["R wrist"]]
    for i in range(10, 40):
        s["joints"]["R index"][i] = list(hips[i] + [0, 0.11, 0.2])
    r = mc.check(s)
    assert not [i for i in r["issues"] if i["kind"] == "hand_in_body"], r["issues"]


def test_a_fingertip_pressing_into_a_thigh_is_resting_but_a_wrist_that_deep_is_inside():
    """A hand resting on a seated character's thigh presses its thumb in a couple of centimetres (sh010's Viktor:
    17-31 mm): not flagged. A wrist that deep is through the leg."""
    s = _with_body(walk())
    knee, hip = np.array(s["joints"]["L knee"]), np.array(s["joints"]["L hip"])

    def under_skin(i, mm):                         # on the front of the thigh, square to it, mm under its surface
        u = (knee[i] - hip[i]) / np.linalg.norm(knee[i] - hip[i])
        front = np.cross(u, [1.0, 0, 0])
        return (hip[i] + knee[i]) / 2 + front / np.linalg.norm(front) * (0.075 - mm / 1000)
    s["joints"]["L thumb"] = [list(p) for p in s["joints"]["L wrist"]]
    for i in range(10, 40):
        s["joints"]["L thumb"][i] = list(under_skin(i, 28))
    assert not [i for i in mc.check(s)["issues"] if i["kind"] == "hand_in_body"]
    for i in range(10, 40):
        s["joints"]["L wrist"][i] = list(under_skin(i, 28))
    hits = [i for i in mc.check(s)["issues"] if i["kind"] == "hand_in_body"]
    assert [(h["frames"], h["text"].split(",")[0]) for h in hits] == [([11, 40], "left hand inside the left thigh")]


def test_spells_inside_a_few_frames_apart_are_one_issue():
    s = _with_body(walk())
    hips = np.array(s["joints"]["hips"])
    _hand_at(s, "R", list(range(30, 34)) + list(range(37, 41)), lambda i: hips[i] + [0, 0, 0.2])
    hits = [i for i in mc.check(s)["issues"] if i["kind"] == "hand_in_body"]
    assert [h["frames"] for h in hits] == [[31, 41]]


def test_as_text_names_issues_with_frames_and_the_clean_numbers():
    s = walk()
    s["joints"]["L knee"][30][1] += 0.04                       # a one-frame knee pop
    res = mc.compact(mc.check(s))
    text = mc.as_text(res, "The walk")
    assert text.startswith(f"The walk, frames {res['frames'][0]}–{res['frames'][1]}: ")
    assert any(i["kind"] == "joint_pop" for i in res["issues"])
    assert f"- [medium] {res['issues'][0]['text']}" in text and "frame" in res["issues"][0]["text"]
    assert "planted feet: left" in text and "hips: travel" in text and "knee and elbow range" in text


def test_as_text_of_a_clean_skipped_or_missing_check():
    assert "No foot slide" in mc.as_text(mc.compact(mc.check(walk())), "The walk")
    assert mc.as_text({"skipped": "no rig"}, "The turn") == "The turn: not measured (no rig)."
    assert mc.as_text(None, "The talk") == "The talk: not measured."
    res = mc.compact(mc.check(walk()), limit=0)
    res["issue_count"] = 3
    assert "and 3 more" in mc.as_text(res)


# ---------- stiff joints ----------

def _freeze_arm(s, side="L", start=0, end=None):
    """The arm carried along rigidly with the shoulder from frame `start`: no swing, no elbow bend."""
    J = s["joints"]
    end = len(J["hips"]) if end is None else end
    for k in ("elbow", "wrist"):
        off = np.array(J[f"{side} {k}"][start]) - np.array(J[f"{side} shoulder"][start])
        for f in range(start, end):
            J[f"{side} {k}"][f] = (np.array(J[f"{side} shoulder"][f]) + off).tolist()
    return s


def _with_spine(s, twist_deg=0.0, cycle=1.0):
    """Chest and neck over the hips; the shoulders counter-rotating by ±twist_deg each step (0 = a locked spine)."""
    J, fps = s["joints"], s["fps"]
    J["chest"], J["neck"] = [], []
    for f, h in enumerate(J["hips"]):
        a = math.radians(twist_deg) * math.sin(2 * math.pi * f / fps / cycle)
        J["chest"].append((np.array(h) + [0, 0, 0.35]).tolist())
        J["neck"].append((np.array(h) + [0, 0.01 * math.sin(2 * math.pi * f / fps / cycle) if twist_deg else 0, 0.55]).tolist())
        for side, x in (("L", 0.18), ("R", -0.18)):
            c = np.array(h) + [0, 0, 0.5]
            J[f"{side} shoulder"][f] = (c + [x * math.cos(a), x * math.sin(a), 0]).tolist()
    return s


def test_a_clean_walk_has_no_stiff_joints():
    res = mc.check(walk())
    assert res["stiff"] == [] and "no stiff joints" in res["summary"]
    assert "stiff" in mc.compact(res)


def test_an_arm_that_doesnt_swing_is_named_with_its_frames():
    res = mc.check(_freeze_arm(walk(), "L", start=20))
    st = [i for i in res["issues"] if i["kind"] == "stiff_joint"]
    assert [i["joint"] for i in st] == ["L shoulder"]                 # the arm, not its elbow as well
    assert st[0]["text"].startswith("left arm doesn't swing, frames ") and st[0]["severity"] == "medium"
    a, b = st[0]["frames"]
    assert 15 <= a <= 30 and b == 72 and "while the body travels" in st[0]["text"]


def _hold_arm_to_chest(s, side="L"):
    """The arm held against the chest from the first frame: it turns and tilts with the chest but doesn't swing."""
    J = s["joints"]

    def frame(f):                                                     # the chest's axes as matrix columns
        up = np.array(J["neck"][f]) - np.array(J["chest"][f])
        up /= np.linalg.norm(up)
        x = np.array(J["R shoulder"][f]) - np.array(J["L shoulder"][f])
        x -= up * (x @ up)
        x /= np.linalg.norm(x)
        return np.stack([x, np.cross(up, x), up], axis=1)

    f0 = frame(0)
    offs = {k: f0.T @ (np.array(J[f"{side} {k}"][0]) - np.array(J[f"{side} shoulder"][0])) for k in ("elbow", "wrist")}
    for f in range(len(J["hips"])):
        for k, off in offs.items():
            J[f"{side} {k}"][f] = (np.array(J[f"{side} shoulder"][f]) + frame(f) @ off).tolist()
    return s


def test_an_arm_held_against_a_twisting_chest_doesnt_swing():
    """Against the hips it moves with the chest's twist, but an arm swings from the shoulders (the base walk with its
    left hand held to the chest, 2027-01-01)."""
    def swaying():                                                    # the chest twisting and rocking as it walks
        s = _with_spine(walk(), twist_deg=12.0)
        for f, n in enumerate(s["joints"]["neck"]):
            n[1] += 0.05 * math.sin(4 * math.pi * f / s["fps"])
        return s

    res = mc.check(_hold_arm_to_chest(swaying()))
    st = [i for i in res["issues"] if i["kind"] == "stiff_joint"]
    assert [i["joint"] for i in st] == ["L shoulder"] and st[0]["frames"] == [1, 72], st
    assert mc.check(swaying())["stiff"] == []                          # both arms swinging: clean


def test_a_body_standing_still_isnt_judged():
    s = walk()
    J = s["joints"]
    for k in J:                                                       # every joint frozen at its first frame
        J[k] = [J[k][0]] * len(J[k])
    res = mc.check(s)
    assert res["stiff"] == []


def test_a_locked_spine_is_named_and_a_twisting_one_isnt():
    locked = mc.check(_with_spine(walk(), twist_deg=0.0))
    assert [x["joint"] for x in locked["stiff"]] == ["spine"]
    i = next(i for i in locked["issues"] if i["kind"] == "stiff_joint")
    assert i["severity"] == "low" and "the spine is locked" in i["text"]
    assert mc.check(_with_spine(walk(), twist_deg=6.0))["stiff"] == []


def turn_in_place(seconds=3.0, fps=24.0, degrees=180.0, head_lead=0.0):
    """Standing, the hips turning by `degrees` over the middle second; the head's yaw `head_lead` degrees ahead while it
    turns (0 = locked to the hips)."""
    n = int(seconds * fps)
    J = {"hips": [], "L hip": [], "R hip": []}
    head = []
    for f in range(n):
        u = min(max((f / fps - 1.0), 0.0), 1.0)
        e = 0.5 - 0.5 * math.cos(math.pi * u)
        yaw = math.radians(degrees * e)
        J["hips"].append([0.0, 0.0, 0.9])
        for s, x in (("L", 0.1), ("R", -0.1)):
            J[f"{s} hip"].append([x * math.cos(yaw), x * math.sin(yaw), 0.9])
        head.append(math.degrees(yaw) + head_lead * math.sin(math.pi * u))
    return {"fps": fps, "first": 1, "joints": J, "head_yaw": head}


def test_a_head_locked_through_a_turn_is_named_and_one_that_leads_isnt():
    locked = mc.check(turn_in_place())
    st = [i for i in locked["issues"] if i["kind"] == "stiff_joint"]
    assert [i["joint"] for i in st] == ["head"] and "while the body turns" in st[0]["text"]
    assert mc.check(turn_in_place(head_lead=20.0))["stiff"] == []


def test_without_the_hip_joints_stiffness_isnt_measured():
    s = walk()
    del s["joints"]["L hip"]
    assert "stiff" not in mc.check(s)


def test_a_toe_that_skims_the_floor_as_it_swings_drags():
    s = walk()
    J = s["joints"]
    toe = np.asarray(J["L toe"])
    ankle = np.asarray(J["L ankle"])
    swing = np.flatnonzero(ankle[:, 2] > 0.081)                   # the left foot in the air
    mid = swing[(swing > 30) & (swing < 50)]                      # its second swing
    toe[mid[1:-1], 2] = toe[:, 2].min() + 0.003                   # scuffing along the floor all through it
    J["L toe"] = toe.tolist()
    r = mc.check(s)
    drag = [i for i in r["issues"] if i["kind"] == "toe_drag"]
    assert len(drag) == 1 and drag[0]["joint"] == "L foot" and r["feet"]["L"]["drags"], r["issues"]
    a, b = drag[0]["frames"]
    assert mid[1] + 1 <= a and b <= mid[-2] + 1 and b - a >= 2
    assert drag[0]["text"].startswith(f"left toe drags along the floor, frames {a}–{b}")
    assert r["feet"]["R"]["drags"] == [] and "toe drag" in r["summary"]


def test_a_clean_swing_clears_the_floor():
    for speed in (1.0, 1.4):
        r = mc.check(walk(speed=speed))
        assert all(f["drags"] == [] for f in r["feet"].values()), r["issues"]


def test_compact_counts_every_issue_by_kind():
    s = walk()
    J = s["joints"]
    toe = np.asarray(J["L toe"])
    swing = np.flatnonzero(np.asarray(J["L ankle"])[:, 2] > 0.081)
    mid = swing[(swing > 30) & (swing < 50)]
    toe[mid[1:-1], 2] = toe[:, 2].min() + 0.003
    J["L toe"] = toe.tolist()
    r = mc.check(s)
    c = mc.compact(r, limit=1)
    assert len(c["issues"]) == 1 and c["issue_count"] == len(r["issues"]) == sum(c["issue_kinds"].values())
    assert c["issue_kinds"].get("toe_drag") == 1


def _arms_by_legs(with_leg=("L",)):
    """The clean walk with each arm's forward swing tied to its own leg's, as a walk's are: against it, or (for the
    sides in ``with_leg``) with it."""
    s = walk()
    J = s["joints"]
    for side in "LR":
        sh = np.asarray(J[f"{side} shoulder"])
        leg = (np.asarray(J[f"{side} ankle"]) - np.asarray(J[f"{side} hip"]))[:, 1]
        sw = 0.5 * (leg - leg.mean()) * (1 if side in with_leg else -1)
        J[f"{side} elbow"] = (sh + np.stack([np.zeros_like(sw), sw * 0.5, np.full_like(sw, -0.28)], axis=1)).tolist()
        J[f"{side} wrist"] = (sh + np.stack([np.zeros_like(sw), sw + 0.08, np.full_like(sw, -0.52)], axis=1)).tolist()
    return s


def test_an_arm_swinging_with_its_own_leg_is_named():
    r = mc.check(_arms_by_legs(("L",)))
    same = [i for i in r["issues"] if i["kind"] == "arm_with_leg"]
    assert [i["joint"] for i in same] == ["L shoulder"] and r["arm_with_leg"][0]["side"] == "L", r["issues"]
    a, b = same[0]["frames"]
    assert b - a >= 24 and same[0]["value"] > 0.3
    assert same[0]["text"].startswith(f"left arm swings with the left leg, frames {a}–{b}")


def test_a_walks_arms_swinging_against_their_legs_are_clean():
    assert mc.check(_arms_by_legs(()))["arm_with_leg"] == []
    for speed in (1.0, 1.4):                              # the plain synthetic walk's loosely tied arms too
        r = mc.check(walk(speed=speed))
        assert r["arm_with_leg"] == [], r["arm_with_leg"]
