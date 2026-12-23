"""A camera set-up from the script's own shot marks: reading the words, and framing the subjects that way."""
import math

import numpy as np
import pytest

from dolly_core import camera as cm

CAST = ["Viktor", "Mira"]
RES = (1920, 804)


def person(name, x=0.0, y=0.0, height=1.8, facing=(0.0, -1.0)):
    return {"name": name, "feet": 0.0, "head_top": height, "eyes": [x, y - 0.08, height * 0.93], "centre": [x, y],
            "facing": [*facing], "shoulders": [[x + 0.2, y, height * 0.82], [x - 0.2, y, height * 0.82]]}


@pytest.mark.parametrize("text,size,angle,subjects", [
    ("MEDIUM WIDE, LOW: Past a table, Viktor waits.", "medium wide", "low", ["Viktor", "Mira"]),
    ("CLOSE ON VIKTOR", "close", "eye", ["Viktor"]),
    ("MEDIUM - ON MIRA", "medium", "eye", ["Mira"]),
    ("EXTREME CLOSE - VIKTOR'S EYES", "extreme close", "eye", ["Viktor"]),
    ("HIGH ANGLE - VIKTOR AND MIRA", "medium", "high", ["Viktor", "Mira"]),
    ("TWO SHOT", "two shot", "eye", ["Viktor", "Mira"]),
    ("OVER THE SHOULDER - ON MIRA", "over the shoulder", "eye", ["Mira"]),
    ("WIDE: The lounge, empty.", "wide", "eye", ["Viktor", "Mira"]),
    ("MEDIUM CLOSE ON VIKTOR", "medium close", "eye", ["Viktor"]),
    ("FULL SHOT - MIRA", "full", "eye", ["Mira"]),
])
def test_the_words_are_read(text, size, angle, subjects):
    m = cm.read_mark(text, CAST)
    assert (m["size"], m["angle"], m["subjects"]) == (size, angle, subjects)


def test_silence_is_a_marked_guess():
    m = cm.read_mark("Viktor sits.", ["Viktor"])
    assert m["size"] == "medium" and m["angle"] == "eye" and m["subjects"] == ["Viktor"]
    assert len(m["guesses"]) == 2 and not m["said"]["size"] and not m["said"]["angle"]   # "Viktor sits." names him
    said = cm.read_mark("CLOSE ON VIKTOR, LOW", CAST)
    assert said["guesses"] == [] and all(said["said"].values())
    assert cm.describe(said) == "close · low angle · on Viktor"
    assert cm.mark_words("MEDIUM WIDE, LOW: Past a table") == "MEDIUM WIDE, LOW"


def _frame(plan, pt):
    return cm.project(pt, plan, RES)


@pytest.mark.parametrize("size", ["full", "medium wide", "medium", "medium close", "close"])
def test_each_size_puts_the_head_near_the_top_and_cuts_where_it_says(size):
    v = person("Viktor")
    plan = cm.plan_camera({"size": size, "angle": "eye", "subjects": ["Viktor"], "guesses": []}, [v], resolution=RES)
    x, top = _frame(plan, [0, 0, 1.8])
    assert abs(x) < 0.05 and 0.6 < top < 0.95                                      # headroom, centred
    share, headroom, _ = cm.FRAMING[size]
    cut = 1.8 + headroom * 1.8 - share * 1.8                                        # where the size cuts the body
    assert -1.0 < _frame(plan, [0, 0, cut + 0.05 * share * 1.8])[1] < -0.8          # just above the frame's bottom edge
    assert _frame(plan, [0, 0, cut - 0.05 * share * 1.8])[1] < -1.0                 # just below it is out of frame
    assert plan["lens"] == cm.FRAMING[size][2]
    assert plan["location"][2] == pytest.approx(v["eyes"][2], abs=0.01)            # eye level
    assert plan["location"][1] < -0.5                                               # in front of him (he faces -Y)


def test_feet_in_a_full_shot_and_the_face_in_an_extreme_close():
    v = person("Viktor")
    full = cm.plan_camera({"size": "full", "angle": "eye", "subjects": ["Viktor"]}, [v], resolution=RES)
    assert -1.0 < _frame(full, [0, 0, 0])[1] < -0.6
    ecu = cm.plan_camera({"size": "extreme close", "angle": "eye", "subjects": ["Viktor"]}, [v], resolution=RES)
    ex, ey = _frame(ecu, v["eyes"])
    assert abs(ex) < 0.05 and abs(ey) < 0.05 and _frame(ecu, [0, 0, 1.8])[1] > 0.9  # the eyes centred, the head cropped


def test_low_and_high_angles_look_up_and_down():
    v = person("Viktor")
    low = cm.plan_camera({"size": "medium", "angle": "low", "subjects": ["Viktor"]}, [v], resolution=RES)
    high = cm.plan_camera({"size": "medium", "angle": "high", "subjects": ["Viktor"]}, [v], resolution=RES)
    pitch = lambda p: math.degrees(math.atan2(p["aim"][2] - p["location"][2], math.dist(p["aim"][:2], p["location"][:2])))
    assert pitch(low) == pytest.approx(20, abs=0.5) and pitch(high) == pytest.approx(-25, abs=0.5)
    assert all(abs(c) < 1.01 for c in _frame(low, [0, 0, 1.8]))                     # still in frame


def test_the_camera_keeps_the_shots_own_side():
    v = person("Viktor")
    current = {"location": [3.0, 0.5, 1.6]}                                          # the shot's camera is off to his left
    plan = cm.plan_camera({"size": "close", "angle": "eye", "subjects": ["Viktor"]}, [v], current=current, resolution=RES)
    assert plan["location"][0] > 0.5 and abs(plan["location"][1]) < plan["location"][0]
    assert any("already looks from" in n for n in plan["notes"])


def test_a_two_shot_fits_both_with_room_at_the_sides():
    v, m = person("Viktor", x=-0.8), person("Mira", x=0.9, height=1.65)
    plan = cm.plan_camera(cm.read_mark("TWO SHOT", CAST), [v, m], resolution=RES)
    xs = [_frame(plan, [p["centre"][0], 0, p["head_top"]])[0] for p in (v, m)]
    assert -0.9 < xs[0] < -0.2 and 0.2 < xs[1] < 0.9
    assert all(-1 < _frame(plan, [p["centre"][0], 0, p["head_top"]])[1] < 1 for p in (v, m))


def test_over_the_shoulder_stands_behind_the_other_one():
    v, m = person("Viktor", y=1.2, facing=(0, -1)), person("Mira", y=-0.2, facing=(0, 1))
    plan = cm.plan_camera(cm.read_mark("OVER THE SHOULDER - ON VIKTOR", CAST), [v, m], resolution=RES)
    assert plan["foreground"] == "Mira" and plan["location"][1] < -0.4                # behind Mira, looking at Viktor
    assert all(abs(c) < 0.6 for c in _frame(plan, v["eyes"]))


def test_what_cant_be_framed_is_refused():
    with pytest.raises(ValueError, match="insert"):
        cm.plan_camera(cm.read_mark("INSERT - THE ENVELOPE", CAST), [person("Viktor")])
    with pytest.raises(ValueError, match="no character"):
        cm.plan_camera(cm.read_mark("CLOSE ON VIKTOR", CAST), [])
    with pytest.raises(ValueError, match="foreground"):
        cm.plan_camera(cm.read_mark("OVER THE SHOULDER - ON VIKTOR", CAST), [person("Viktor")])


def test_someone_named_but_not_in_the_file_is_noted():
    plan = cm.plan_camera(cm.read_mark("CLOSE ON MIRA", CAST), [person("Viktor")], resolution=RES)
    assert plan["subjects"] == ["Viktor"] and any("not in the shot file" in n for n in plan["notes"])
    assert "framing everyone in the shot file" in plan["guesses"]


def test_look_at_round_trips():
    loc, tgt = [2.0, -3.0, 1.5], [0.0, 0.0, 1.2]
    e = cm.look_at_euler(loc, tgt)
    m = cm.euler_matrix(e)
    fwd = -m[:, 2]
    assert np.allclose(fwd, (np.array(tgt) - loc) / np.linalg.norm(np.array(tgt) - loc), atol=1e-6)
    assert abs(m[2, 0]) < 1e-9                                                       # no roll: camera X stays level


def test_a_seated_figure_is_framed_by_its_standing_height_and_its_head():
    seated = dict(person("Viktor", height=1.45), stature=2.0)
    seated["eyes"] = [0.15, -0.08, 1.35]                                             # leaning forward, head off the hips
    plan = cm.plan_camera({"size": "close", "angle": "eye", "subjects": ["Viktor"]}, [seated], resolution=RES)
    assert plan["frame_height_m"] == pytest.approx(0.25 * 2.0)                       # a close by his size, not his seated height
    x, y = _frame(plan, seated["eyes"])
    assert abs(x) < 0.05 and 0.0 < y < 0.6                                           # his head centred across, eyes upper half
    full = cm.plan_camera({"size": "full", "angle": "eye", "subjects": ["Viktor"]}, [seated], resolution=RES)
    assert full["frame_height_m"] == pytest.approx(1.25 * 1.45, abs=0.001)                     # head to toe as he sits


def test_what_blocks_the_subject_is_said_in_words():
    hits = {"Viktor": [{"part": "chest", "blocker": "Table_Round.001", "collection": "SET • lounge"},
                       {"part": "hips", "blocker": "Table_Round.001", "collection": "SET • lounge"}],
            "Mira": [{"part": "eyes", "blocker": "Viktor body", "collection": "CHAR • Viktor"},
                     {"part": "head", "blocker": "Viktor body", "collection": "CHAR • Viktor"}],
            "Yuriy": []}
    assert cm.blockers(hits) == ["the table round covers Viktor's chest and hips", "Viktor covers Mira's face"]
    assert cm.blockers({"Viktor": [{"part": "knees", "blocker": "WineGlass", "collection": ""}]}) == ["the wine glass covers Viktor's knees"]
