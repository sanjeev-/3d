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
