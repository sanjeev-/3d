"""Motion tests on the base rig (a turn in place, a talk): built by forward kinematics, transferred by the retarget,
and measured like the real rig would be."""
import numpy as np
import pytest

from dolly_core import motioncheck as mc
from dolly_core import motiontests as mt
from dolly_core import retarget as rt

from test_retarget import _leg_joints  # noqa: E402  (same folder)


@pytest.fixture(scope="module")
def sk():
    return rt.rig_skeleton()


@pytest.fixture(scope="module")
def tests(sk):
    return mt.motion_tests(sk, fps=24)


def test_names_sit_next_to_the_walk(tests):
    assert mt.action_names() == {"turn": "Zen • turn in place — motion test", "talk": "Zen • talk — motion test"}
    assert {k: t["action"] for k, t in tests.items()} == mt.action_names()
    assert all(t["action"].endswith("motion test") for t in tests.values())     # the walk fallbacks skip these


def test_the_turn_turns_half_round_in_place(sk):
    cap, truth = mt.turn_capture(sk, 30)
    assert truth["yaw"][0] == 0 and truth["yaw"][-1] == pytest.approx(np.pi)
    turning = np.where(np.diff(truth["yaw"]) > 1e-6)[0]
    assert 1.8 <= (turning[-1] - turning[0]) / 30 <= 2.2                         # about 2 s
    for s in "LR":                                                               # each foot steps twice
        steps = sum(1 for a, b in zip(truth["planted"][s], truth["planted"][s][1:]) if a and not b)
        assert steps == 2
    assert (truth["planted"]["L"] | truth["planted"]["R"]).all()                # always a foot on the ground


@pytest.mark.parametrize("key", ["turn", "talk"])
def test_each_test_passes_the_motion_check(sk, tests, key):
    plan = tests[key]["body"]
    r = mc.check({"fps": 24, "first": 1, "joints": _leg_joints(plan, sk)})
    assert r["ok"], r["issues"]
    assert plan["report"]["max_planted_slide_m"] == 0
    hips = np.array(plan["targets"]["hips"])
    assert np.linalg.norm(hips[-1, :2] - hips[0, :2]) < 0.01                  # it ends where it started
    assert set(plan["controls"]) == set(rt.CONTROLS)


def test_the_turn_ends_facing_back(tests):
    q = np.array(tests["turn"]["body"]["controls"][rt.HIPS]["rotation_quaternion"])
    assert abs(q[0, 0]) > 0.99 and abs(q[-1, 0]) < 0.05                       # rest, then a half turn about its axis


def test_the_talk_stands_and_speaks(tests):
    t = tests["talk"]
    plan, face = t["body"], t["face"]
    assert plan["contacts"] == {"L": [[0, plan["frames"] - 1]], "R": [[0, plan["frames"] - 1]]}   # feet never lift
    assert all(len(v) == t["frames"] for v in face.values())
    assert max(face["jawOpen"]) > 0.3 and max(face["browInnerUp"]) > 0.4
    blinks = np.array(face["eyeBlinkLeft"])
    closed = np.where(blinks > 0.99)[0]
    assert len(closed) and sum(1 for a, b in zip(closed, closed[1:]) if b - a > 1) + 1 == 3      # three blinks, fully shut
    assert face["eyeBlinkLeft"] == face["eyeBlinkRight"]
    head = np.array(plan["controls"][rt.HEAD]["rotation_quaternion"])
    assert np.ptp(head, axis=0).max() > 0.05                                  # the head moves as it speaks
    hand = np.array(plan["targets"]["R hand"])
    assert np.ptp(hand[:, 2]) > 0.05                                          # and the right hand gestures


def test_the_turn_has_no_face_keys(tests):
    assert tests["turn"]["face"] is None and "foot contacts" in tests["turn"]["summary"]
