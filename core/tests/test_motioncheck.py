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
