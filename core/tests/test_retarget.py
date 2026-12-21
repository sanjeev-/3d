"""Body capture -> rig controls, against synthetic captures made by forward kinematics on the base rig."""
import json

import numpy as np
import pytest

from dolly_core import retarget as rt


@pytest.fixture(scope="module")
def sk():
    return rt.rig_skeleton()


@pytest.fixture(scope="module")
def walk(sk):
    cap, truth = rt.synthetic_capture(sk, "walk", seconds=4)
    return cap, truth, rt.retarget(cap, sk, fps=30)


def jitter(a):
    return float(np.abs(np.diff(np.asarray(a, float), 2, axis=0)).mean())


def test_skeleton_has_every_control_and_walk_key(sk):
    data = json.loads((rt.resources.files("dolly_core") / "rigs/zen_base.json").read_text())
    assert set(data["keyed_by_walk"]) == set(rt.CONTROLS)
    assert all(c in sk["bones"] for c in rt.CONTROLS)


def test_tpose_comes_back_as_the_rest_pose(sk):
    cap, _ = rt.synthetic_capture(sk, "tpose", seconds=1)
    plan = rt.retarget(cap, sk, fps=24)
    assert plan["frames"] == 24 and set(plan["controls"]) == set(rt.CONTROLS)
    for c in rt.CONTROLS:
        loc = np.array(plan["controls"][c]["location"])
        q = np.array(plan["controls"][c]["rotation_quaternion"])
        assert np.abs(loc).max() < 0.005, c                    # millimetres (the hips settle so legs aren't locked straight)
        assert np.abs(q - [1, 0, 0, 0]).max() < 1e-3, c
    assert plan["report"]["travel_m"] == 0 and plan["report"]["contacts"] == {"L": 1, "R": 1}


def test_walk_is_recovered(walk):
    cap, truth, plan = walk
    assert plan["frames"] == len(cap["frames"])
    hips = np.array(plan["targets"]["hips"])
    assert np.abs(hips - truth["hips"]).max() < 0.02               # root motion from the planted feet, to 2 cm over 3 m
    for s in "LR":
        ank = np.array(plan["targets"][f"{s} foot"])
        assert np.abs(ank - truth["ankle"][s]).max() < 0.06
        assert np.abs(ank - truth["ankle"][s])[truth["planted"][s]].max() < 0.025
        assert np.abs(np.array(plan["targets"][f"{s} hand"]) - truth["wrist"][s]).max() < 0.05
    assert plan["report"]["travel_m"] == pytest.approx(0.7 * 119 / 30, abs=0.03)


def test_contacts_match_the_steps_and_planted_feet_never_move(walk):
    cap, truth, plan = walk
    for s in "LR":
        found = np.zeros(plan["frames"], bool)
        for a, b in plan["contacts"][s]:
            found[a:b + 1] = True
            seg = np.array(plan["targets"][f"{s} foot"][a:b + 1])
            assert np.abs(seg - seg[0]).max() == 0                  # locked: no sliding at all
        assert (found == truth["planted"][s]).mean() > 0.95
    assert plan["report"]["max_planted_slide_m"] == 0
    assert plan["report"]["contacts"]["L"] >= 3 and plan["report"]["contacts"]["R"] >= 3


def test_rig_proportions_not_the_performers(sk, walk):
    _, _, base = walk
    cap, truth = rt.synthetic_capture(sk, "walk", seconds=4, scale={"leg": 1.2, "arm": 0.85, "torso": 1.1, "all": 1.05})
    plan = rt.retarget(cap, sk, fps=30)
    rig = rt._Rig(sk)
    for s in "LR":
        leg = rig.len[s, "thigh"] + rig.len[s, "shin"]
        knee, ank = np.array(plan["targets"][f"{s} knee"]), np.array(plan["targets"][f"{s} foot"])
        err = abs(np.linalg.norm(knee - ank, axis=1) - rig.len[s, "shin"])     # the rig's shin, not the performer's
        assert np.median(err) < 0.01 and err.max() < 0.07            # (the ankle is locked, the knee is free: IK closes it)
        assert np.abs(ank - np.array(base["targets"][f"{s} foot"])).max() < 0.05     # same motion as the rig-sized one
        assert leg > 0.7
    assert plan["report"]["travel_m"] == pytest.approx(base["report"]["travel_m"], abs=0.05)


def test_noisy_capture_comes_out_smooth_with_feet_still_planted(sk, walk):
    cap, truth, clean = walk
    noisy, _ = rt.synthetic_capture(sk, "walk", seconds=4, noise=0.01, seed=3)
    plan = rt.retarget(noisy, sk, fps=30)
    j = rt.LM["left_wrist"]
    raw = np.array([[f["world_pose"][j][k] for k in "xyz"] for f in noisy["frames"]])
    assert jitter(plan["targets"]["L hand"]) < 0.2 * jitter(raw)
    for c in ("C Head 1", "C Spine 3", "C Hips 1"):
        assert jitter(plan["controls"][c]["rotation_quaternion"]) < 0.003
    assert plan["report"]["max_planted_slide_m"] == 0
    assert abs(plan["report"]["contacts"]["L"] - clean["report"]["contacts"]["L"]) <= 1
    assert np.abs(np.array(plan["targets"]["hips"]) - truth["hips"]).max() < 0.12


def test_hidden_landmarks_are_filled_and_reported(sk):
    cap, truth = rt.synthetic_capture(sk, "walk", seconds=4, hide={"left_elbow": (30, 45), "right_ear": (0, 119)})
    plan = rt.retarget(cap, sk, fps=24)
    rep = plan["report"]
    assert rep["dropped_landmarks"] == {"left_elbow": 16, "right_ear": 120}
    assert rep["never_seen"] == ["right_ear"] and rep["not_keyed"] == {}     # the head turns by the eyes instead
    el = np.array(plan["targets"]["L elbow"])
    assert np.abs(np.diff(el, axis=0)).max() < 0.06                 # no jump to the garbage positions
    assert "landmarks filled" in rt.summary(plan)


def test_resamples_to_the_shot_rate_and_quaternions_stay_continuous(sk):
    cap, _ = rt.synthetic_capture(sk, "walk", seconds=3, fps=60)
    plan = rt.retarget(cap, sk, fps=24)
    assert plan["frames"] == 72 and plan["report"]["source_fps"] == pytest.approx(60)
    for c in rt.CONTROLS:
        q = np.array(plan["controls"][c]["rotation_quaternion"])
        assert (np.sum(q[1:] * q[:-1], axis=1) > 0.9).all(), c
    json.dumps(plan)                                               # plain JSON


def test_no_body_is_an_error(sk):
    with pytest.raises(ValueError, match="no frames"):
        rt.retarget({"fps": 30, "frames": []}, sk)
    with pytest.raises(ValueError, match="visible body"):
        rt.retarget({"fps": 30, "frames": [{"time": 0, "pose": [], "world_pose": [], "face": {}}]}, sk)


def test_waist_up_take_keys_only_the_upper_body(sk):
    legs = [f"{side}_{k}" for side in ("left", "right") for k in ("knee", "ankle", "heel", "foot_index")]
    cap, _ = rt.synthetic_capture(sk, "walk", seconds=2, hide={n: (0, 59) for n in legs})
    plan = rt.retarget(cap, sk, fps=24)
    assert set(plan["controls"]) == set(rt.CONTROLS) - {rt.foot_target(s) for s in "LR"} - {rt.leg_pole(s) for s in "LR"}
    assert set(plan["controls"]["C Hips 1"]) == {"rotation_quaternion"}           # the hips keep their place
    assert "location" in plan["controls"]["C Spine 2"] and plan["report"]["contacts"] == {"L": 0, "R": 0}
    assert plan["report"]["hips_lowered_frames"] == 0
    text = rt.summary(plan)
    assert "hips stay where they are" in text and "left leg" in text and "right leg" in text
    one_arm, _ = rt.synthetic_capture(sk, "walk", seconds=2, hide={"left_wrist": (0, 59)})
    p2 = rt.retarget(one_arm, sk, fps=24)
    assert rt.hand_target("L") not in p2["controls"] and rt.hand_target("R") in p2["controls"]
    assert "location" in p2["controls"]["C Hips 1"]
    fingers, _ = rt.synthetic_capture(sk, "walk", seconds=2, hide={"right_pinky": (0, 30)})
    p3 = rt.retarget(fingers, sk, fps=24)
    assert set(p3["controls"][rt.hand_target("R")]) == {"location"}            # placed, but keeps its own turn
    assert set(p3["controls"][rt.hand_target("L")]) == {"location", "rotation_quaternion"}
    assert "right hand keeps their own turn" in rt.summary(p3)


def test_no_torso_is_an_error(sk):
    cap, _ = rt.synthetic_capture(sk, "walk", seconds=1, hide={"left_shoulder": (0, 29)})
    with pytest.raises(ValueError, match="hips and shoulders"):
        rt.retarget(cap, sk)
