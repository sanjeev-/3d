"""Review renders of the real base_male (local Blender, short frame counts)."""
import pytest

from dolly_worker.review import run_review_renders, talk_plan

from .test_agent import REPO, LocalStore, Recorder

BASE = REPO / "projects/common/assets/characters/base/base_male.blend"
pytestmark = pytest.mark.skipif(not BASE.exists(), reason="needs the common base models")


def test_talk_plan_has_mouth_motion():
    t = talk_plan()
    assert t["frames"] > 48 and max(t["channels"]["jawOpen"]) > 0.3


def test_review_renders_of_a_base_model(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = {"style/base/male.blend": store.put_file(BASE)[0]}
    out = run_review_renders(reporter=Recorder(), store=store, target="style/base/male.blend", inputs=inputs,
                             turntable_frames=8, walk_frames=6)
    assert out["report"]["height_m"] == pytest.approx(2.0, abs=0.01)      # standing, in the rest pose
    assert set(out["videos"]) == {"turntable", "walk", "talk"} and len(out["stills"]["turntable"]) == 8
    assert set(out["expressions"]) == {"neutral", "smile", "talk", "blink", "surprise", "frown"}
    assert out["motion"]["frames"] == [1, 6] and "L knee" in out["motion"]["joints"]      # the walk, measured


def test_review_renders_include_the_motion_tests(tmp_path):
    """A base model with turn and talk tests (proposed by run_motion_tests): the review renders film each next to the
    walk (the turn full body, the talk waist up with its face), measure each, and hand their stills to the reviewer."""
    from dolly_worker.motion import run_motion_tests
    from dolly_worker.rounds import images_of
    store = LocalStore(tmp_path / "blobs")
    target = "style/base/male.blend"
    rec = Recorder()
    run_motion_tests(reporter=rec, store=store, target=target, inputs={target: store.put_file(BASE)[0]})
    with_tests = next(d for e, d in rec.events if e == "proposal")["items"][0]["new"]
    out = run_review_renders(reporter=Recorder(), store=store, target=target, inputs={target: with_tests},
                             turntable_frames=8, walk_frames=6)
    assert set(out["videos"]) == {"turntable", "walk", "talk", "test_turn", "test_talk"}
    assert out["report"]["tests"]["turn"]["framing"] == "full" and out["report"]["tests"]["talk"]["framing"] == "close"
    tests = out["tests"]
    assert set(tests) == {"turn", "talk"} and tests["turn"]["frames"] == 72 and tests["talk"]["frames"] == 177
    for key, t in tests.items():
        assert t["label"] and t["about"] and t["action"].endswith("motion test")
        assert t["motion"]["ok"], (key, t["motion"]["issues"])          # no slide, pops, flipped knees or hands inside
        assert len(out["stills"][f"test_{key}"]) == 6
    assert images_of(out)["test_talk"] == out["stills"]["test_talk"]
    assert out["motion"]["frames"] == [1, 6]                              # the walk is still the walk
