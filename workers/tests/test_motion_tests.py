"""Motion tests (a turn in place and a talk) proposed on the real base models, next to the walk: keyed, measured by the
motion check, filmed."""
import json

import pytest

from dolly_worker.blender import run
from dolly_worker.motion import motion_check, run_change_motion, run_motion_tests, sample_motion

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
    mouth = tests["talk"]["motion"]["mouth"]                   # the talk's mouth against its line's words: in sync
    assert mouth["from"] == "words" and mouth["ok"] and mouth["loud_frames"] > 24 and not mouth.get("skipped"), mouth
    assert "mouth" not in tests["turn"]["motion"] or tests["turn"]["motion"]["mouth"] is None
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


TURN = "Zen • turn in place — motion test"
LOCK_HEAD = """
import bpy
rig = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones)
act = bpy.data.actions["%s"]
rig.animation_data.action = act
if hasattr(rig.animation_data, "action_slot") and act.slots:
    rig.animation_data.action_slot = act.slots[0]
a, b = (int(f) for f in act.frame_range)
for f in range(a, b + 1):              # the spine, neck and head at rest on the hips: the head turns only with them
    for name in ("C Spine 1", "C Spine 2", "C Spine 3", "C Neck 1", "C Head 1"):
        pb = rig.pose.bones[name]
        if pb.rotation_mode == "QUATERNION":
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.keyframe_insert("rotation_quaternion", frame=f)
        else:
            pb.rotation_euler = (0, 0, 0)
            pb.keyframe_insert("rotation_euler", frame=f)
bpy.ops.wm.save_mainfile()
print("DOLLY_LOCKED", a, b)
""" % TURN


STRIP_EYES = """
import bpy
for o in bpy.context.scene.objects:                # a character without ARKit eye keys (the stare check can't run)
    keys = o.data.shape_keys if o.type == "MESH" else None
    for kb in list(keys.key_blocks) if keys else ():
        if kb.name.startswith("eye"):
            o.shape_key_remove(kb)
bpy.ops.wm.save_mainfile()
print("DOLLY_STRIPPED")
"""


def test_the_head_turn_is_sampled_on_a_rig_without_eye_keys(tmp_path):
    """On a rig without ARKit eye keys (the base male with them taken out), the head's yaw is still sampled, so the
    turn test's head is judged (it leads the turn: no stiff joints), and a head keyed locked to the hips is named."""
    if not BASES["male"].exists():
        pytest.skip("needs the common base models")
    store = LocalStore(tmp_path / "blobs")
    target = "style/base/male.blend"
    h = store.put_file(BASES["male"])[0]
    rec = Recorder()
    run_motion_tests(reporter=rec, store=store, target=target, inputs={target: h})
    new = tmp_path / "new.blend"
    new.write_bytes(store.get_bytes(next(d for e, d in rec.events if e == "proposal")["items"][0]["new"]))
    (tmp_path / "strip.py").write_text(STRIP_EYES)
    assert "DOLLY_STRIPPED" in run(new, tmp_path / "strip.py")
    info, samples = sample_motion(new, tmp_path / "s", action=TURN)
    assert "face" not in samples and samples["head_yaw"], info
    yaw = samples["head_yaw"]
    assert 160 < abs(yaw[-1] - yaw[0]) < 200, (yaw[0], yaw[-1])               # about half a turn
    clean = motion_check(new, tmp_path / "c", action=TURN)
    assert clean["stiff"] == [], clean["stiff"]
    (tmp_path / "lock.py").write_text(LOCK_HEAD)
    assert "DOLLY_LOCKED" in run(new, tmp_path / "lock.py")
    locked = motion_check(new, tmp_path / "l", action=TURN)
    st = [i for i in locked["issues"] if i["kind"] == "stiff_joint"]
    assert "head" in [i["joint"] for i in st], locked["issues"]
    head = next(i for i in st if i["joint"] == "head")
    assert "the head is locked to the body" in head["text"] and "while the body turns" in head["text"]
