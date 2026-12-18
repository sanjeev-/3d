import pytest

from marionette.face_arkit import ARKIT_52, expand_recipes, mirror_op, symmetric


def test_all_52_arkit_names_have_recipes():
    recipes = expand_recipes()
    assert len(ARKIT_52) == len(set(ARKIT_52)) == 52
    assert list(recipes) == list(ARKIT_52)
    assert all(recipes.values())


def test_right_side_is_mirror_of_left():
    recipes = expand_recipes()
    for name in ARKIT_52:
        if name.endswith("Left"):
            right = recipes[name[:-4] + "Right"]
            assert right == [mirror_op(op) for op in recipes[name]]
            # One-sided shapes must not leak onto the other side; mouthLeft
            # legitimately moves both corners.
            if not any(op[1].startswith("R ") for op in recipes[name] if op[0] != "iris"):
                assert not any(op[1].startswith("L ") for op in right if op[0] != "iris")


@pytest.mark.parametrize("op, expected", [
    (("loc", "L Cheek", (.1, .2, .3)), ("loc", "R Cheek", (-.1, .2, .3))),
    (("rot", "C Jaw", (0, 0, 1), 4), ("rot", "C Jaw", (0, 0, -1), 4)),
    (("rot", "L UpperEyelids", (1, 0, 0), 35), ("rot", "R UpperEyelids", (1, 0, 0), 35)),
    (("iris", "L", (.12, .05)), ("iris", "R", (-.12, .05))),
])
def test_mirror_op(op, expected):
    assert mirror_op(op) == expected
    assert mirror_op(mirror_op(op)) == op


def test_symmetric_lists_centre_bones_once():
    ops = symmetric([("loc", "C Jaw", (0, 0, 1)), ("loc", "L Cheek", (1, 0, 0))])
    assert ops == [("loc", "C Jaw", (0, 0, 1)), ("loc", "L Cheek", (1, 0, 0)), ("loc", "R Cheek", (-1, 0, 0))]


def test_mismatched_table_rejected():
    with pytest.raises(ValueError, match="missing"):
        expand_recipes(left={}, centre={})


def test_read_live_link_csv_maps_names_and_timecode(tmp_path):
    from marionette.face_arkit import read_live_link_csv

    path = tmp_path / "take.csv"
    path.write_text("Timecode,BlendshapeCount,EyeBlinkLeft,JawOpen,HeadYaw\n"
                    "01:00:00:00.000,3,0.1,0.2,0.0\n"
                    "01:00:00:30.000,3,0.3,0.4,0.5\n"
                    "01:00:01:00.000,3,0.5,0.6,0.0\n")
    times, channels = read_live_link_csv(path, fps=60)
    assert times == [0.0, 0.5, 1.0]
    assert channels["eyeBlinkLeft"] == [0.1, 0.3, 0.5]
    assert channels["jawOpen"] == [0.2, 0.4, 0.6]
    assert channels["HeadYaw"] == [0.0, 0.5, 0.0]


def test_calibrate_neutral_removes_resting_offset():
    from marionette.face_arkit import calibrate_neutral

    out = calibrate_neutral({"eyeLookDownLeft": [0.3] * 18 + [0.65, 1.0]})
    assert out["eyeLookDownLeft"][0] == 0.0
    assert out["eyeLookDownLeft"][-1] == pytest.approx(1.0)
    assert out["eyeLookDownLeft"][-2] == pytest.approx(0.5)


def test_resample_interpolates_to_shot_rate():
    from marionette.face_arkit import resample

    assert resample([0.0, 1.0], [0.0, 1.0], fps=4, frames=5) == pytest.approx([0, .25, .5, .75, 1])


def test_trim_take_rezeroes_and_holds_over_a_gap():
    from marionette.face_arkit import trim_take

    times, ch = trim_take([0.0, 1.0, 4.5, 5.0, 9.0], {"jawOpen": [0, .1, .2, .3, .4]}, 4.0, 8.0)
    assert times == [0.0, 0.5, 1.0]
    assert ch["jawOpen"] == [.2, .2, .3]


def test_head_rotation_maps_arkit_axes_to_character_space():
    import math
    import numpy as np
    from marionette.face_arkit import head_rotation

    forward = np.array([0, -1, 0])
    # Positive yaw turns the face toward the character's left (+X).
    assert (np.array(head_rotation(math.radians(30), 0, 0)) @ forward)[0] > 0.4
    # Positive pitch looks down (-Z).
    assert (np.array(head_rotation(0, math.radians(30), 0)) @ forward)[2] < -0.4
    # Positive roll tips the top of the head toward the character's right (-X).
    assert (np.array(head_rotation(0, 0, math.radians(30))) @ np.array([0, 0, 1]))[0] < -0.4
