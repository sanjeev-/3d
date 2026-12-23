"""Eyes that look alive: blinks completed and added, saccades, lids following the gaze; and the stare check."""
import numpy as np
import pytest

from dolly_core import eyes
from dolly_core import motioncheck as mc

FPS = 24


def take(seconds=20, blinks=(3.0,), peak=0.86, looks=None):
    """A face take's eye channels: a few partial blinks (as Live Link Face reads them), eyes still unless ``looks``."""
    n = int(seconds * FPS)
    t = np.arange(n) / FPS
    lid = np.zeros(n)
    for b in blinks:
        lid = np.maximum(lid, peak * np.exp(-0.5 * ((t - b) / 0.06) ** 2))
    face = {"eyeBlinkLeft": lid.tolist(), "eyeBlinkRight": lid.tolist()}
    for k in eyes.LOOKS:
        face[k] = [0.05] * n
    if looks is not None:
        face.update({k: v.tolist() for k, v in looks(t).items()})
    return {"frames": n, "face": face, "head_yaw": [0.0] * n}


def total(s, layer, k):
    return np.asarray(s["face"].get(k, [0] * s["frames"])) + np.asarray(layer["channels"].get(k, [0] * s["frames"]))


def test_partial_blinks_close_fully_and_long_gaps_get_blinks():
    s = take(20, blinks=(3.0,))
    layer = eyes.eye_layer(s, FPS)
    rep = layer["report"]
    assert rep["take_blinks"] == 1 and len(rep["completed"]) == 1
    lids = total(s, layer, "eyeBlinkLeft")
    assert lids[int(3.0 * FPS)] >= 0.98                                   # the take's own blink, now shut
    closes = [b["frame"] for b in eyes.find_blinks(lids, {"blink_peak": 0.97})]
    gaps = np.diff([0] + closes + [s["frames"]]) / FPS
    assert gaps.max() <= 6.5 and len(rep["added"]) >= 2                   # never more than ~6 s open
    assert all(1.5 <= g <= 6.5 for g in np.diff(closes) / FPS)            # irregular, but every 2-6 s
    assert lids.max() <= 1.0 and np.all(np.asarray(layer["channels"]["eyeBlinkLeft"]) >= 0)
    assert total(s, layer, "eyeBlinkRight").tolist() == lids.tolist()


def test_a_blink_closes_fast_and_opens_slower():
    sh = eyes.blink_shape(FPS)
    k = int(np.argmax(sh))
    closing, opening = k + 1, len(sh) - k - int((sh == 1).sum())
    assert sh.max() == 1 and closing < opening and len(sh) / FPS < 0.4


def test_still_eyes_get_saccades_and_moving_eyes_are_left_alone():
    still = eyes.eye_layer(take(12), FPS)
    assert still["report"]["saccades"] >= 4 and "eyeLookInLeft" in still["channels"] or "eyeLookOutLeft" in still["channels"]
    x = np.asarray(still["channels"].get("eyeLookOutLeft", [0] * 288)) - np.asarray(still["channels"].get("eyeLookInLeft", [0] * 288))
    jumps = np.abs(np.diff(x))
    assert (jumps < 1e-6).mean() > 0.7                                    # mostly holds, with quick jumps between
    moving = eyes.eye_layer(take(12, looks=lambda t: {"eyeLookOutLeft": 0.3 + 0.3 * np.sin(t), "eyeLookInRight": 0.3 + 0.3 * np.sin(t)}), FPS)
    assert moving["report"]["saccades"] == 0 and not any(k.startswith("eyeLook") for k in moving["channels"])


def test_the_eyes_lead_a_head_turn():
    s = take(6)
    n = s["frames"]
    t = np.arange(n) / FPS
    s["head_yaw"] = (60 / (1 + np.exp(-(t - 3) * 6))).tolist()          # turns 60° to its left around 3 s
    layer = eyes.eye_layer(s, FPS, saccade_x=0.0, saccade_y=0.0)
    x = total(s, layer, "eyeLookOutLeft") - total(s, layer, "eyeLookInLeft")
    assert x[int(2.8 * FPS)] > x[int(1.0 * FPS)] + 0.2                    # looking left before the head gets there


def test_lids_follow_a_downward_look():
    s = take(4, looks=lambda t: {"eyeLookDownLeft": 0.5 + 0.4 * np.sin(t), "eyeLookDownRight": 0.5 + 0.4 * np.sin(t)})
    layer = eyes.eye_layer(s, FPS, max_gap=99)
    assert layer["report"]["lids_follow"] and max(layer["channels"]["eyeBlinkLeft"]) > 0.2


def test_same_seed_same_layer():
    assert eyes.eye_layer(take(15), FPS, seed=3) == eyes.eye_layer(take(15), FPS, seed=3)
    assert eyes.eye_layer(take(15), FPS, seed=3) != eyes.eye_layer(take(15), FPS, seed=4)
    assert "blinks added" in eyes.summary(eyes.eye_layer(take(15), FPS)["report"])


def test_the_stare_check_finds_dead_eyes():
    s = take(12, blinks=())
    issues = eyes.stare_check(s["face"], s["head_yaw"], FPS)
    assert [i["kind"] for i in issues] == ["dead_stare"] and "never blinks" in issues[0]["text"]
    s = take(6, blinks=(1.0, 4.0), peak=1.0)
    n = s["frames"]
    s["head_yaw"] = np.clip((np.arange(n) / FPS - 2) * 40, 0, 80).tolist()  # the head turns 80° in 2 s, the eyes don't
    issues = eyes.stare_check(s["face"], s["head_yaw"], FPS)
    assert {i["kind"] for i in issues} == {"fixed_eyes"}
    lively = eyes.eye_layer(s, FPS)
    face = {k: total(s, lively, k).tolist() for k in eyes.CHANNELS}
    assert eyes.stare_check(face, s["head_yaw"], FPS) == []               # the layer brings them back


def test_the_motion_check_reports_the_stare():
    s = take(10, blinks=())
    n = s["frames"]
    samples = {"fps": FPS, "first": 1, "joints": {"hips": [[0, 0, 1]] * n}, "face": s["face"], "head_yaw": s["head_yaw"]}
    r = mc.check(samples)
    assert not r["ok"] and r["issues"][0]["kind"] == "dead_stare" and r["issues"][0]["frames"][0] == 1
    assert r["eyes"] == {"blinks": 0, "seconds": 10.0, "closes_fully": False} and "dead stare" in r["summary"]
    assert "eyes" in mc.compact(r)
    assert "eyes" not in mc.check({"fps": FPS, "joints": {"hips": [[0, 0, 1]] * n}})


def test_too_short_is_refused():
    with pytest.raises(ValueError):
        eyes.eye_layer({"frames": 1, "face": {}}, FPS)
