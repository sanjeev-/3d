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
        assert np.abs(loc).max() < 0.01, c                     # millimetres (the hips settle so legs aren't locked straight:
                                                                # a straight leg is a soft limit, approached, never reached)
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
        assert found[truth["planted"][s]].mean() > 0.95             # every flat-footed frame is a plant ...
        for a, b in plan["contacts"][s]:                            # ... and the foot is down: at most the frame it
            assert truth["swing"][s][a:b + 1].sum() <= 1            # touches (the lock may hold into the first frames
                                                                    # of the heel rising, never into the swing)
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
    # 1 cm of noise on every landmark, integrated over 2.8 m of travel: 5-17 cm off across seeds (2026-12-24)
    assert np.abs(np.array(plan["targets"]["hips"]) - truth["hips"]).max() < 0.18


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


# ---------- tuning before Apply ----------
def test_default_plan_records_its_settings_and_a_preview(walk):
    _, _, plan = walk
    assert plan["options"] == {"trim": None, "smoothing": 1.0, "foot_lock": True, "hands_off_body": True, "toes_clear": True}
    pv = plan["preview"]
    assert set(pv["points"]) >= {"head", "neck", "hips", "L knee", "R ankle", "L wrist"}
    assert all(len(v) == plan["frames"] for v in pv["points"].values())
    assert all(a in pv["points"] and b in pv["points"] for a, b in pv["bones"])
    # the preview's ankles are the feet the rig is keyed to
    assert pv["points"]["L ankle"][10] == pytest.approx(plan["targets"]["L foot"][10], abs=0.001)
    assert "tuned" not in rt.summary(plan)


def test_trim_keeps_only_the_captured_frames_asked_for(sk, walk):
    cap, _, full = walk
    plan = rt.retarget(cap, sk, fps=30, trim=[31, 90])
    assert plan["frames"] == 60 and plan["report"]["source_frames"] == 60 and plan["report"]["captured_frames"] == 120
    assert plan["options"]["trim"] == [31, 90] and "captured frames 31–90" in rt.summary(plan)
    # the same motion, from frame 31 on (the root starts again from zero, so compare the pose, not the travel)
    a = np.array(plan["controls"]["C Spine 3"]["rotation_quaternion"][10:20])
    b = np.array(full["controls"]["C Spine 3"]["rotation_quaternion"][40:50])
    assert np.abs(a - b).max() < 0.05


def test_smoothing_strength_changes_the_jitter(sk):
    noisy, _ = rt.synthetic_capture(sk, "walk", seconds=4, noise=0.01, seed=3)
    none = rt.retarget(noisy, sk, fps=30, smoothing=0)
    default = rt.retarget(noisy, sk, fps=30)
    heavy = rt.retarget(noisy, sk, fps=30, smoothing=2.5)
    j = lambda p: jitter(p["targets"]["L hand"])
    assert j(none) > 1.5 * j(default) and j(default) > 1.2 * j(heavy)
    assert "smoothing ×2.5" in rt.summary(heavy) and heavy["options"]["smoothing"] == 2.5


def test_foot_locking_off_lets_the_feet_follow_the_capture(sk):
    noisy, _ = rt.synthetic_capture(sk, "walk", seconds=4, noise=0.01, seed=3)
    locked = rt.retarget(noisy, sk, fps=30)
    free = rt.retarget(noisy, sk, fps=30, foot_lock=False)
    assert locked["report"]["max_planted_slide_m"] == 0 and free["report"]["max_planted_slide_m"] > 0.002
    assert free["options"]["foot_lock"] is False and "feet not locked" in rt.summary(free)
    assert free["report"]["contacts"] == locked["report"]["contacts"]        # contacts still found (and drive travel)


@pytest.mark.parametrize("opts,msg", [({"trim": [10, 5]}, "after the first"), ({"trim": [0, 5]}, "after the first"),
                                       ({"trim": "x"}, "first and last"), ({"smoothing": 9}, "from 0"), ({"smoothing": "lots"}, "a number")])
def test_settings_that_cant_be_used_are_refused(opts, msg):
    with pytest.raises(ValueError, match=msg):
        rt.tuning(opts)


def test_a_trim_past_the_end_is_refused(sk, walk):
    cap, _, _ = walk
    with pytest.raises(ValueError, match="at most 120"):
        rt.retarget(cap, sk, fps=30, trim=[1, 500])


def _leg_joints(plan, skeleton):
    """The hips, hip joints, knees and ankles the rig would show: the knee from a two-bone IK onto each foot target,
    bending towards where the plan's knee is (as the pole does), so the motion check can measure the plan itself."""
    rig = rt._Rig(skeleton)
    pts = plan["preview"]["points"]
    J = {"hips": plan["targets"]["hips"]}
    for s in "LR":
        H, T = np.array(pts[f"{s} hip"]), np.array(plan["targets"][f"{s} foot"])
        K0 = np.array(plan["targets"][f"{s} knee"])
        a, b = rig.len[s, "thigh"], rig.len[s, "shin"]
        knees = []
        for h, t, k0 in zip(H, T, K0):
            u = (t - h) / np.linalg.norm(t - h)
            d = min(np.linalg.norm(t - h), 0.9999 * (a + b))
            w = k0 - (h + t) / 2
            w = w - np.dot(w, u) * u
            w /= np.linalg.norm(w)
            x = (a * a - b * b + d * d) / (2 * d)
            knees.append(h + u * x + w * np.sqrt(max(a * a - x * x, 0.0)))
        J.update({f"{s} hip": H, f"{s} knee": np.array(knees), f"{s} ankle": T})
        J.update({f"{s} {p}": np.array(plan["targets"][f"{s} {p}"]) for p in ("heel", "ball")})
    return J


@pytest.mark.parametrize("heel_strike", [True, False], ids=["heel strike", "flat landing"])
@pytest.mark.parametrize("fps", [24.0, 30.0, 60.0])
def test_feet_lift_off_without_popping(sk, fps, heel_strike):
    """The lock used to let go towards where the free foot had been, and the 30 -> 24 fps resample kinked the swing:
    every lift-off jumped the foot 30-38 mm off its path (motion check, 2026-12-22). Planted feet stay at 0 mm."""
    from dolly_core import motioncheck as mc
    cap, _ = rt.synthetic_capture(sk, "walk", seconds=4, fps=30, heel_strike=heel_strike)
    plan = rt.retarget(cap, sk, fps=fps)
    r = mc.check({"fps": fps, "first": 1, "joints": _leg_joints(plan, sk)})
    assert not [i for i in r["issues"] if i["kind"] in ("position_pop", "foot_slide")], r["issues"]
    lift = lambda s, f: any(b + 1 <= f <= b + 1 + round(6 * fps / 24) for _, b in plan["contacts"][s])   # 1-based
    assert not [i for i in r["issues"] if i["kind"] == "joint_pop" and lift(i["joint"][0], i["frame"])], r["issues"]
    assert plan["report"]["max_planted_slide_m"] == 0
    assert min(plan["report"]["contacts"].values()) >= 3


def test_a_foot_still_low_but_already_swinging_isnt_planted(sk):
    """Contacts end when the foot starts to move against the body, not only when it rises: a plant held while the foot
    swings forward squeezes the swing into fewer frames, and it snaps."""
    cap, truth = rt.synthetic_capture(sk, "walk", seconds=4, fps=30)
    plan = rt.retarget(cap, sk, fps=24)
    for s in "LR":
        swinging = [i for i in range(plan["frames"]) if truth["swing"][s][min(round(i * 30 / 24), 119)]]
        for a, b in plan["contacts"][s]:
            assert len([i for i in swinging if a <= i <= b]) <= 1, (s, a, b)    # at most a frame into the swing


def test_resampling_follows_a_curve_not_straight_lines():
    t = np.arange(0, 1.0001, 1 / 30)
    pts = np.zeros((len(t), 33, 3))
    pts[:, :, 0] = np.sin(2 * np.pi * t)[:, None]
    out = rt._resample(t, pts, 24.0)
    tt = np.arange(len(out)) / 24.0
    assert np.abs(out[:, 0, 0] - np.sin(2 * np.pi * tt)).max() < 0.002        # linear would be off by ~0.005
    assert out.shape == (25, 33, 3) and out[0, 0, 0] == pytest.approx(0.0) and out[-1, 0, 0] == pytest.approx(0, abs=1e-9)


def _knee_pops(J, fps):
    from dolly_core import motioncheck as mc
    return [i for i in mc.check({"fps": fps, "first": 1, "joints": J})["issues"] if i["kind"] == "joint_pop"]


def test_the_synthetic_walk_lands_on_its_heel_and_doesnt_pop_itself(sk):
    """The test motion lands heel first, toes up 12 degrees and flat after 12% of the stance, and its legs never lock
    straight: a test capture that pops can't show whether the transfer does."""
    for fps in (24, 30):
        cap, truth = rt.synthetic_capture(sk, "walk", seconds=4, fps=fps)
        J = {"hips": truth["hips"]} | {f"{s} {k}": truth[k][s] for s in "LR" for k in ("hip", "knee", "ankle")}
        assert not _knee_pops(J, fps)
        for s in "LR":                                     # each stance starts on the heel: not yet flat, not swinging
            p, w = truth["planted"][s], truth["swing"][s]
            landings = [i for i in range(1, len(p)) if w[i - 1] and not w[i]]
            assert len(landings) >= 3 and all(not p[i] for i in landings)


@pytest.mark.parametrize("capture_fps", [24, 30])
@pytest.mark.parametrize("fps", [24.0, 30.0, 60.0])
def test_a_heel_strike_lands_without_popping(sk, fps, capture_fps):
    """A foot that snapped flat on landing popped the knee (14-16 degrees in a frame at 24 fps, the motion check on
    the keyed walk, 2026-12-23). The heel is now held while the toes come down and the ankle rolls over it into the
    plant: no knee pop, no foot pop and no slide anywhere in the walk, and planted feet don't move at all."""
    from dolly_core import motioncheck as mc
    cap, _ = rt.synthetic_capture(sk, "walk", seconds=4, fps=capture_fps)
    plan = rt.retarget(cap, sk, fps=fps)
    r = mc.check({"fps": fps, "first": 1, "joints": _leg_joints(plan, sk)})
    assert not [i for i in r["issues"] if i["kind"] in ("joint_pop", "position_pop", "foot_slide")], r["issues"]
    assert plan["report"]["max_planted_slide_m"] == 0
    assert all(r["feet"][s]["max_slide_mm"] <= 1.5 for s in "LR")       # heel and ball, through strike, plant and roll


def test_the_heel_is_held_while_the_toes_come_down(sk):
    cap, truth = rt.synthetic_capture(sk, "walk", seconds=4, fps=24)
    plan = rt.retarget(cap, sk, fps=24)
    held = 0
    for s in "LR":
        heel, ball = np.array(plan["targets"][f"{s} heel"]), np.array(plan["targets"][f"{s} ball"])
        for a, b in plan["contacts"][s]:
            if a < 3:
                continue
            # the frames just before the plant with the heel down and the toes still up: the heel is already where the
            # plant has it
            strike = [i for i in range(a - 3, a) if ball[i, 2] - heel[i, 2] > 0.004 and heel[i, 2] - heel[a, 2] < 0.001]
            held += len(strike)
            for i in strike:
                assert np.linalg.norm(heel[i] - heel[a]) < 0.0005, (s, i, a)
            assert ball[a - 3, 2] > ball[a, 2] + 0.004                   # ... and the toes came down onto the plant
    assert held >= 6


def test_a_clip_that_starts_on_a_heel_strike_is_already_walking(sk):
    """The left foot lands on its heel on the clip's first frame: the body is already moving (at its first plant's
    speed) and the heel stays where it struck."""
    cap, truth = rt.synthetic_capture(sk, "walk", seconds=4, fps=30)
    plan = rt.retarget(cap, sk, fps=30)
    hips = np.array(plan["targets"]["hips"])
    assert np.abs(hips[:6, 1] - truth["hips"][:6, 1]).max() < 0.003
    heel = np.array(plan["targets"]["L heel"])
    a = plan["contacts"]["L"][0][0]
    assert a >= 1 and np.linalg.norm(heel[0] - heel[a]) < 0.0005


# ---------- hands off the body ----------

def _hands_on_belly(sk):
    return rt.synthetic_hand_on_belly(sk), None


def _torso_share(plan, side="L"):
    """Per frame, how far the wrist is from the torso's axis as a share of its surface (below 1: inside)."""
    from dolly_core import motioncheck as mc
    P = {k: np.array(v) for k, v in plan["preview"]["points"].items()}
    caps = rt.body_capsules(rt._Rig(rt.rig_skeleton()))
    torso = {"from": "hips", "to": "neck", "across": ["R hip", "L hip"], "half_width": caps[0]["half_width"],
             "half_depth": caps[0]["half_depth"]}
    return mc._inside(P[f"{side} wrist"], P, torso)


def test_a_hand_on_the_belly_is_kept_just_above_the_rigs_belly(sk):
    cap, _ = _hands_on_belly(sk)
    off = rt.retarget(cap, sk, fps=30, hands_off_body=False)
    on = rt.retarget(cap, sk, fps=30)
    assert _torso_share(off)[60:95].max() < 0.75                     # without it: well inside the rig's belly
    share = _torso_share(on)
    assert share[60:95].min() >= 1.0                                 # with it: on or above the surface throughout
    assert share[60:95].max() < 1.6                                  # ... and still on the belly, not pushed away
    rep = on["report"]["hands_kept_off_body_frames"]
    assert rep["L"] > 35 and rep["R"] == 0
    assert "left hand kept off the body" in rt.summary(on) and on["options"]["hands_off_body"] is True
    assert "hands not kept off the body" in rt.summary(off)
    # the right hand (out in the T-pose) and every frame before the reach are untouched
    assert on["targets"]["R hand"] == off["targets"]["R hand"] and on["targets"]["L hand"][:20] == off["targets"]["L hand"][:20]


def test_the_push_eases_in_and_out_without_popping_the_hand(sk):
    from dolly_core import motioncheck as mc
    cap, _ = _hands_on_belly(sk)
    plan = rt.retarget(cap, sk, fps=30)
    P = plan["preview"]["points"]
    res = mc.check({"fps": 30, "first": 1, "joints": {k: P[k] for k in ("hips", "L shoulder", "L elbow", "L wrist")}})
    assert not [i for i in res["issues"] if i["kind"] in ("position_pop", "joint_pop")], res["issues"]
    w = np.array(plan["targets"]["L hand"])
    free = np.array(rt.retarget(cap, sk, fps=30, hands_off_body=False)["targets"]["L hand"])
    kink = lambda a: np.linalg.norm(np.diff(a, 2, axis=0), axis=1).max()
    assert kink(w) < 1.2 * kink(free)                                 # it settles no harder than the reach itself moves
    # the elbow follows the hand (the arm keeps its lengths)
    upper = np.linalg.norm(np.array(P["L elbow"]) - np.array(P["L shoulder"]), axis=1)
    assert np.ptp(upper) < 0.005


def test_the_body_can_be_given_as_measured_from_the_mesh(sk):
    cap, _ = _hands_on_belly(sk)
    thin = [dict(b, half_width=b["half_width"] * 0.15, half_depth=b["half_depth"] * 0.15)
            for b in rt.body_capsules(rt._Rig(sk))]
    plan = rt.retarget(cap, sk, fps=30, body=thin)                   # a slim body: the hand is already clear of it
    assert plan["report"]["hands_kept_off_body_frames"]["L"] == 0 and plan["report"]["body_from"] == "mesh"
    est = rt.retarget(cap, sk, fps=30)
    assert est["report"]["body_from"] == "skeleton" and "(the body estimated from the skeleton)" in rt.summary(est)
    assert rt.retarget(cap, sk, fps=30, hands_off_body=False)["report"]["body_from"] is None


def _scuffing(sk):
    """A shuffle: the ankles rise only 3 mm mid-swing, so on the rig the toes drag along the floor."""
    return rt.synthetic_capture(sk, "walk", seconds=4, fps=30, step_height=0.003)[0]


def _ball_low_fast(plan, fps):
    """Frames where a swinging foot's ball is within 6 mm of the floor and moving fast: motioncheck's toe drag."""
    from dolly_core import motioncheck as mc
    out = {}
    for s in "LR":
        ball = np.asarray(plan["targets"][f"{s} ball"])
        planted = np.zeros(len(ball), bool)
        for a, b in plan["contacts"][s]:
            planted[a:b + 1] = True
        out[s] = mc.drags(ball, planted, fps, mc.DEFAULTS)
    return out


def test_a_scuffing_toe_is_lifted_clear_of_the_floor(sk):
    cap = _scuffing(sk)
    off = rt.retarget(cap, sk, fps=24, toes_clear=False)
    on = rt.retarget(cap, sk, fps=24)
    assert all(_ball_low_fast(off, 24).values()), "the shuffle should drag without the lift"
    assert _ball_low_fast(on, 24) == {"L": [], "R": []}
    assert all(on["report"]["toes_lifted_frames"][s] > 0 for s in "LR") and off["report"]["toes_lifted_frames"] == {"L": 0, "R": 0}
    assert on["options"]["toes_clear"] and off["options"]["toes_clear"] is False
    assert "left foot and right foot lifted clear of the floor mid-swing" in rt.summary(on)
    assert "toes not kept off the floor" in rt.summary(off)
    for s in "LR":          # planted frames and the two next to them untouched, the lift smooth and never down
        a, b = np.asarray(on["targets"][f"{s} foot"]), np.asarray(off["targets"][f"{s} foot"])
        for s0, s1 in on["contacts"][s]:
            assert np.allclose(a[max(0, s0 - 2):s1 + 3], b[max(0, s0 - 2):s1 + 3])
        lift = a[:, 2] - b[:, 2]
        assert lift.min() >= -1e-9 and lift.max() < 0.03 and np.abs(np.diff(lift, 2)).max() < 0.006
    assert on["report"]["max_planted_slide_m"] == 0


def test_a_clean_walk_isnt_lifted(walk):
    _, _, plan = walk
    assert plan["report"]["toes_lifted_frames"] == {"L": 0, "R": 0}
