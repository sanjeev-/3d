"""Motion tests (a turn in place and a talk) proposed on the real base models, next to the walk: keyed, measured by the
motion check, filmed."""
import json

import pytest

from dolly_worker.blender import run
from dolly_worker.motion import run_change_motion, run_motion_tests

from .test_agent import REPO, LocalStore, Recorder

BASES = {t: REPO / f"projects/common/assets/characters/base/base_{t}.blend" for t in ("male", "female")}

ACTIONS = """
import bpy, json
rig = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones)
face = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks]
print("ACTIONS " + json.dumps({"rig": rig.animation_data.action.name,
      "actions": {a.name: {"fake": a.use_fake_user, "range": list(a.frame_range), "slots": len(a.slots)} for a in bpy.data.actions},
      "face_actions": sorted({o.data.shape_keys.animation_data.action.name for o in face
                              if o.data.shape_keys.animation_data and o.data.shape_keys.animation_data.action})}))
"""


@pytest.mark.parametrize("kind", ["male", "female"])
def test_turn_and_talk_are_proposed_next_to_the_walk(tmp_path, kind):
    if not BASES[kind].exists():
        pytest.skip("needs the common base models")
    store = LocalStore(tmp_path / "blobs")
    target = f"style/base/{kind}.blend"
    h = store.put_file(BASES[kind])[0]
    rec = Recorder()
    out = run_motion_tests(reporter=rec, store=store, target=target, inputs={target: h})
    proposal = next(d for e, d in rec.events if e == "proposal")
    item = proposal["items"][0]
    assert item["old"] == h and item["new"] != h and item["path"] == target
    tests = item["checks"]["motion_tests"]
    assert set(tests) == {"turn", "talk"} and out["tests"]["turn"]["ok"] and out["tests"]["talk"]["ok"]
    for key, t in tests.items():
        m = t["motion"]
        assert m["ok"], (key, m["issues"])                           # no slide, pops or flipped knees
        assert all(f["max_slide_mm"] < 3 for f in m["feet"].values())
    assert tests["turn"]["frames"] == 72 and tests["turn"]["motion"]["hips"]["net_m"] < 0.05     # it turns in place
    assert any("is unchanged" in s for s in item["steps"])
    # in the proposed file: the walk is still the rig's action; the tests sit beside it, kept, with the talk's face
    new = tmp_path / "new.blend"
    new.write_bytes(store.get_bytes(item["new"]))
    (tmp_path / "actions.py").write_text(ACTIONS)
    log = run(new, tmp_path / "actions.py")
    info = json.loads(next(l for l in log.splitlines() if l.startswith("ACTIONS ")).split(" ", 1)[1])
    assert info["rig"].startswith("Zen • forward walk") and info["face_actions"] == []
    acts = info["actions"]
    assert acts["Zen • turn in place — motion test"]["fake"] and acts["Zen • talk — motion test"]["range"] == [1.0, 177.0]
    assert acts["Zen • talk — motion test (face)"]["slots"] >= 1
    # proposing again replaces the tests instead of piling up copies
    rec2 = Recorder()
    run_motion_tests(reporter=rec2, store=store, target=target, inputs={target: item["new"]})
    again = tmp_path / "again.blend"
    again.write_bytes(store.get_bytes(next(d for e, d in rec2.events if e == "proposal")["items"][0]["new"]))
    names = json.loads(next(l for l in run(again, tmp_path / "actions.py").splitlines() if l.startswith("ACTIONS ")).split(" ", 1)[1])["actions"]
    assert sorted(n for n in names if "motion test" in n) == sorted(n for n in acts if "motion test" in n)


def test_each_test_is_filmed(tmp_path):
    if not BASES["male"].exists():
        pytest.skip("needs the common base models")
    store = LocalStore(tmp_path / "blobs")
    target = "style/base/male.blend"
    h = store.put_file(BASES["male"])[0]
    rec = Recorder()
    run_motion_tests(reporter=rec, store=store, target=target, inputs={target: h})
    item = next(d for e, d in rec.events if e == "proposal")["items"][0]
    tests = {k: t["action"] for k, t in item["checks"]["motion_tests"].items()}
    out = run_change_motion(reporter=Recorder(), store=store, target=target, inputs={target: h}, old=h, new=item["new"],
                            max_frames=4, tests=tests)
    assert out["before"] and out["after"] and set(out["tests"]) == {"turn", "talk"}
    for v in out["tests"].values():
        assert store.get_bytes(v)[4:8] == b"ftyp"                        # an MP4
