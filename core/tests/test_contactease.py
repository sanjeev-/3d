"""Easing a walk's knees through each heel strike: a two-bone leg solved like the rig's IK, with an ankle that slams
into the ground at full swing speed (as the base walk's does), before and after the plan."""
import numpy as np
import pytest

from dolly_core import contactease as ce
from dolly_core import motioncheck as mc

FPS, THIGH, CALF = 24, 0.45, 0.45
CYCLE, SWING, STEP = 24, 10, 0.7      # frames per stride, of them in the air; metres a stride


def ankle_path(n: int, phase: int) -> np.ndarray:
    """One foot's ankle: planted under the hips' mid-stance, then a swing that moves at full speed right up to the
    frame it lands (the slam)."""
    speed = STEP / CYCLE
    stance = CYCLE - SWING
    p = np.zeros((n, 3))
    for f in range(n):
        k, t = divmod(f - phase, CYCLE)
        plant = (k * CYCLE + phase + stance / 2) * speed + 0.2
        if t < stance:
            x, z = plant, 0.08
        else:
            u = (t - stance) / SWING                    # 0 → 1 over the swing, linear in x: no slowing before contact
            x, z = plant + STEP * u, 0.08 + 0.12 * np.sin(np.pi * u) ** 0.5
        p[f] = [x, 0.1 if phase else -0.1, z]
    return p


def solve(hip: np.ndarray, ankle: np.ndarray) -> np.ndarray:
    """The knee of a two-bone leg from hip to ankle, bending forward (+x), as the rig's IK does."""
    d = ankle - hip
    L = np.minimum(np.linalg.norm(d, axis=1), THIGH + CALF - 1e-6)
    u = d / np.linalg.norm(d, axis=1, keepdims=True)
    a = (THIGH**2 - CALF**2 + L**2) / (2 * L)
    h = np.sqrt(np.maximum(THIGH**2 - a**2, 0))
    fwd = np.cross(np.cross(u, [1.0, 0, 0]), u)         # in the sagittal plane, pointing forward
    fwd /= np.maximum(np.linalg.norm(fwd, axis=1, keepdims=True), 1e-9)
    fwd *= np.sign(fwd[:, :1] + 1e-9)
    return hip + u * a[:, None] + fwd * h[:, None]


def walk(ankles: dict) -> dict:
    n = len(ankles["L"])
    hips = np.stack([np.arange(n) * STEP / CYCLE + 0.2, np.zeros(n), np.full(n, 0.86)], axis=1)
    J = {"hips": hips}
    for s, a in ankles.items():
        hip = hips + [0, a[0, 1], 0]
        J.update({f"{s} hip": hip, f"{s} ankle": a, f"{s} knee": solve(hip, a), f"{s} heel": a - [0, 0, 0.08]})
    return {"fps": FPS, "first": 1, "joints": {k: v.tolist() for k, v in J.items()}}


def controls(ankles: dict) -> dict:
    n = len(ankles["L"])
    quat = [[1.0, 0, 0, 0]] * n
    return {s: {"bone": f"foot_{s}", "first": 1, "location": a.tolist(), "rotation_quaternion": quat} for s, a in ankles.items()}


def applied(ankles: dict, p: dict) -> dict:
    out = {s: a.copy() for s, a in ankles.items()}
    for s in out:
        b = p["bones"].get(f"foot_{s}")
        if b:
            for f, v in zip(b["frames"], b["location"]):
                out[s][f - 1] = v
    return out


@pytest.fixture
def slam():
    n = 4 * CYCLE
    return {"L": ankle_path(n, 0), "R": ankle_path(n, CYCLE // 2)}


def test_a_slamming_heel_is_found_at_each_strike(slam):
    s = walk(slam)
    found = ce.strikes(s)
    assert found and all(x["jolt"] > ce.DEFAULTS["jolt_deg"] for x in found)
    for x in found:                                      # each at a landing: the frame the swing ends
        assert (x["index"] - (0 if x["side"] == "L" else CYCLE // 2)) % CYCLE in (0, 1, CYCLE - 1)
    assert {x["side"] for x in found} == {"L", "R"}


def test_easing_softens_the_knee_and_keeps_the_plants(slam):
    s = walk(slam)
    p = ce.plan(s, controls(slam))
    eased = [x for x in p["strikes"] if not x.get("skipped")]
    assert eased and p["window"] == 4
    new = applied(slam, p)
    after = walk(new)
    for x in eased:
        ang_b, ang_a = ce.knee_angles(s, x["side"]), ce.knee_angles(after, x["side"])
        k = x["index"]
        assert ce.jolts(ang_a)[k] < 0.6 * ce.jolts(ang_b)[k], x      # the knee slows into the contact
        assert ce.jolt_near(after, x["side"], x["frame"]) < 0.6 * x["jolt"] == 0.6 * ce.jolt_near(s, x["side"], x["frame"])
    for side in "LR":          # only frames just before a strike changed; each strike and the plant after it are untouched
        for f in np.flatnonzero(np.abs(new[side] - slam[side]).max(axis=1) > 1e-9):
            assert any(0 < x["index"] - f < p["window"] for x in eased if x["side"] == side)
    # the check sees the same plants, and the slide is no worse
    rb, ra = mc.check(s), mc.check(after)
    for side in "LR":
        assert ra["feet"][side]["contacts"] == rb["feet"][side]["contacts"]
        assert ra["feet"][side]["max_slide_mm"] <= rb["feet"][side]["max_slide_mm"] + 0.1
    # the eased foot never dips under the floor it lands on
    for side in "LR":
        assert new[side][:, 2].min() >= slam[side][:, 2].min() - 1e-6


def test_a_walk_that_lands_softly_is_left_alone(slam):
    s = walk(slam)
    p = ce.plan(s, controls(slam))
    again = ce.plan(walk(applied(slam, p)), controls(applied(slam, p)))
    assert not [x for x in again["strikes"] if not x.get("skipped")]
    assert again["bones"] == {} and ce.summary(again).startswith("no heel strike")


def test_a_strike_without_a_controller_or_room_is_skipped(slam):
    s = walk(slam)
    c = controls(slam)
    del c["R"]
    p = ce.plan(s, c)
    assert all(x["skipped"] == "no foot controller" for x in p["strikes"] if x["side"] == "R")
    assert set(p["bones"]) == {"foot_L"}
    short = ce.plan(s, controls(slam), window=200)       # no room before any strike
    assert short["bones"] == {} and all(x.get("skipped") for x in short["strikes"])


def test_quaternions_stay_unit_and_on_one_side(slam):
    s = walk(slam)
    c = controls(slam)
    n = len(slam["L"])
    ang = np.linspace(0, 0.6, n)
    q = np.stack([np.cos(ang / 2), np.sin(ang / 2), np.zeros(n), np.zeros(n)], axis=1)
    q[1::2] *= -1                                       # the same turns, every other one written the other way round
    c["L"]["rotation_quaternion"] = q.tolist()
    p = ce.plan(s, c)
    rot = np.asarray(p["bones"]["foot_L"]["rotation_quaternion"])
    assert np.allclose(np.linalg.norm(rot, axis=1), 1.0)
    frames = p["bones"]["foot_L"]["frames"]
    want = np.abs(np.cos(ang[np.asarray(frames) - 1] / 2))
    assert np.allclose(np.abs(rot[:, 0]), want, atol=0.02)   # close to the real turn, not swung the long way
    # each written the way the key it replaces was, so the curve between keys doesn't flip
    assert all(np.dot(r, q[f - 1]) > 0 for r, f in zip(rot, frames))


def test_summary_names_the_strikes(slam):
    p = ce.plan(walk(slam), controls(slam))
    text = ce.summary(p)
    assert text.startswith("eased ") and "left heel at frames" in text and "right heel at frames" in text


def slapping_foot(n: int = 60) -> dict:
    """A walk whose forefoot drops faster and faster onto the floor (it slaps), the controller being the ball."""
    ball = np.zeros((n, 3))
    for f in range(n):
        k, t = divmod(f, 24)
        drop = [0.12, 0.11, 0.095, 0.07, 0.04, 0.0]             # frames 0-5 of each cycle: falling, faster each frame
        ball[f] = [k * 0.7 + 0.03 * min(t, 5), 0.1, 0.02 + (drop[t] if t < 6 else (0.0 if t < 16 else 0.12))]
    hips = np.stack([np.arange(n) * 0.7 / 24, np.zeros(n), np.full(n, 0.9)], axis=1)
    return {"fps": FPS, "first": 1, "joints": {"hips": hips.tolist(), "L ball": ball.tolist()}}, ball


def test_a_slapping_forefoot_is_lowered_into_its_landing():
    s, ball = slapping_foot()
    found = ce.flats(s)
    assert [x["frame"] for x in found] == [6, 30, 54] and all(x["mm"] >= 30 for x in found)   # 40 mm in its last frame
    assert mc.check(s)["feet"]["L"]["slaps"] == [6, 30, 54]
    c = {"L": {"bone": "foot_L", "first": 1, "location": ball.tolist()}}
    p = ce.plan(s, c)
    done = [x for x in p["flats"] if not x.get("skipped")]
    assert [x["frame"] for x in done] == [6, 30, 54]            # the first from the clip's first frame
    assert done[0]["frames"] == [2, 5] and all(x["frames"] == [x["frame"] - 5, x["frame"] - 1] for x in done[1:])
    new = ball.copy()
    for f, v in zip(p["bones"]["foot_L"]["frames"], p["bones"]["foot_L"]["location"]):
        new[f - 1] = v
    after = {**s, "joints": {**s["joints"], "L ball": new.tolist()}}
    assert ce.flats(after) == [] and mc.check(after)["feet"]["L"]["slaps"] == []
    for x in done:                                               # it lands on the same frame, slower
        assert ce.drop_at(after, "L", x["frame"]) < 0.5 * ce.drop_at(s, "L", x["frame"])
        assert np.allclose(new[x["index"]], ball[x["index"]])
    assert new[:, 2].min() >= ball[:, 2].min() - 1e-9           # never through the floor
    assert "lowered 3 forefoot landings" in ce.summary(p)
