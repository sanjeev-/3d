"""Body capture onto the rig: make keyframes (no Blender), key them on the base model and on Viktor in sh010."""
import json

import pytest

from dolly_core import retarget as rt
from dolly_worker.blender import SCRIPTS, run
from dolly_worker.performance import run_apply, run_retarget

from .test_agent import REPO, LocalStore, Recorder

ROOT = REPO / "scratch/dolly_import/poc_mystery_remake"
BASE = "style/base/male.blend"
SHOT = "scenes/sh010/sh010.blend"
SEATED = "scenes/sh010/mocap/original_capture.json"          # a real, waist-up MediaPipe capture
staged = pytest.mark.skipif(not (ROOT / BASE).exists(), reason="needs the staged POC import (and Blender)")

PROBE = """
import bpy, json, sys
from mathutils import Vector
args = sys.argv[sys.argv.index("--") + 1:]
names, first, last, coll = json.loads(args[0]), int(args[1]), int(args[2]), args[3]
world = len(args) > 4 and args[4] == "world"
objs = bpy.data.collections[coll].all_objects if coll else bpy.context.scene.objects
rig = next(o for o in objs if o.type == "ARMATURE" and "C Hips 1" in o.data.bones)
out = {n: [] for n in names}
for f in range(first, last + 1):
    bpy.context.scene.frame_set(f)
    if f == first:
        out["_matrix_world"] = [list(r) for r in rig.matrix_world]
    for n in names:
        out[n].append(list(rig.matrix_world @ rig.pose.bones[n].head if world else rig.pose.bones[n].head))
print("PROBE " + json.dumps(out))
"""


def probe(blend, tmp_path, names, first, last, coll="", world=False):
    """Bone heads frame by frame: in armature space, or in world space (with world=True)."""
    (tmp_path / "probe.py").write_text(PROBE)
    out = run(blend, tmp_path / "probe.py", json.dumps(names), str(first), str(last), coll, "world" if world else "")
    return json.loads(next(l for l in out.splitlines() if l.startswith("PROBE ")).split(" ", 1)[1])


def dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def test_make_keyframes_stores_the_plan(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    cap, _ = rt.synthetic_capture(rt.rig_skeleton(), "walk", seconds=2)
    h = store.put_bytes(json.dumps(cap).encode())
    rec = Recorder()
    out = run_retarget(reporter=rec, store=store, capture="scenes/sh010/performance/reference/a1/capture.json",
                       inputs={"scenes/sh010/performance/reference/a1/capture.json": h}, fps=24, rig=rt.rig_skeleton())
    plan = json.loads(store.get_bytes(out["plan"]))
    assert plan["kind"] == "body" and plan["frames"] == out["frames"] == 48 and out["report"]["contacts"]["L"] >= 1
    assert "foot contacts" in out["summary"] and any(k == "heartbeat" for k, _ in rec.events)


@staged
def test_walk_keys_onto_the_base_model_with_planted_feet(tmp_path):
    sk = rt.rig_skeleton()
    cap, truth = rt.synthetic_capture(sk, "walk", seconds=4, fps=24)
    plan = rt.retarget(cap, sk, fps=24)
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    out = run(blend, SCRIPTS / "apply_body.py", str(tmp_path / "plan.json"), "", "1")
    rep = json.loads(next(l for l in out.splitlines() if l.startswith("DOLLY_BODY ")).split(" ", 1)[1])
    assert rep["channels"] == 13 * 7 and rep["end_frame"] == plan["frames"]
    n = plan["frames"]
    # in the world: the base walk also moves the rig object, and that travel is cancelled (rep["object_travel_m"]),
    # so the capture lands where it was performed, from where the rig stands at the start frame
    got = probe(blend, tmp_path, ["L Foot 1", "R Foot 1", "L Calf 1", "R Calf 1", "L Thigh 1", "R Thigh 1", "L Hand 1"], 1, n,
                world=True)
    m0 = got["_matrix_world"]
    w = lambda p: [sum(m0[i][j] * (list(p) + [1.0])[j] for j in range(4)) for i in range(3)]   # armature -> world at the start
    scale = (sum(m0[i][0] ** 2 for i in range(3))) ** 0.5
    assert rep["object_travel_m"] > 1.0                      # the base walk's object travel, cancelled
    for s in "LR":
        for k in range(n):                                   # the IK feet reach the plan's ankles
            assert dist(got[f"{s} Foot 1"][k], w(plan["targets"][f"{s} foot"][k])) < 0.002 * scale
        for a, b in plan["contacts"][s]:                     # and a planted foot doesn't slide, in the world
            seg = got[f"{s} Foot 1"][a:b + 1]
            assert max(dist(p, seg[0]) for p in seg) < 0.001 * scale
        for k in range(n):                                   # knees stay close to the captured knees (no flips)
            assert dist(got[f"{s} Calf 1"][k], w(truth["knee"][s][k])) < 0.1 * scale
    assert max(dist(got["L Hand 1"][k], w(plan["targets"]["L hand"][k])) for k in range(n)) < 0.005 * scale


@staged
@pytest.mark.skipif(not (ROOT / SEATED).exists(), reason="needs sh010's body capture")
def test_a_seated_take_keys_the_upper_body_of_viktor_as_a_change(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = {p: store.put_file(ROOT / p)[0] for p in (SHOT, "settings/lounge/lounge.blend", "characters/viktor/viktor.blend")
              if (ROOT / p).exists()}
    cap = json.loads((ROOT / SEATED).read_text())
    plan = rt.retarget(cap, rt.rig_skeleton(), fps=24)
    assert plan["hips_from"] == "file" and "C Hips 1 location" in plan["report"]["not_keyed"]
    keys = "scenes/sh010/performance/reference/a1/keys.json"
    inputs[keys] = store.put_bytes(json.dumps(plan).encode())
    before_dir = tmp_path / "before"
    store.materialize(inputs, before_dir)
    names = ["C Hips 1", "L Foot 1", "L Hand 1"]
    before = probe(before_dir / SHOT, tmp_path, names, 1, 60, "CHAR • Viktor")
    rec = Recorder()
    out = run_apply(reporter=rec, store=store, target=SHOT, inputs=inputs, kind="body", character="CHAR • Viktor",
                    character_name="Viktor", start_frame=1, fps=24, plan=keys, label="original.mov")
    item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
    assert item["old"] == inputs[SHOT] and item["new"] != item["old"] and item["preview_before"] and item["preview_after"]
    assert out["frames"] == plan["frames"] and out["hips_from"] == "file"
    motion = item["checks"]["motion"]                                            # measured on the keyed rig, report only
    assert motion["frames"] == [1, plan["frames"]] and motion["summary"] and out["motion"] == motion
    assert any(s.startswith("motion check: ") for s in item["steps"])
    after_dir = tmp_path / "after"
    store.materialize(dict(inputs, **{SHOT: item["new"]}), after_dir)
    after = probe(after_dir / SHOT, tmp_path, names, 1, 60, "CHAR • Viktor")
    for k in range(60):
        assert dist(after["C Hips 1"][k], before["C Hips 1"][k]) < 1e-4           # he stays in his chair
        assert dist(after["L Foot 1"][k], before["L Foot 1"][k]) < 1e-3           # legs untouched
        want = [t + h - a for t, h, a in zip(plan["targets"]["L hand"][k], after["C Hips 1"][k], plan["targets"]["hips"][k])]
        assert dist(after["L Hand 1"][k], want) < 0.005                         # hands where the capture puts them


@staged
def test_a_tuned_plan_keys_only_its_trimmed_frames(tmp_path):
    sk = rt.rig_skeleton()
    cap, _ = rt.synthetic_capture(sk, "walk", seconds=4, fps=30)
    plan = rt.retarget(cap, sk, fps=24, trim=[16, 105], smoothing=0.5)
    assert plan["frames"] == 72 and plan["options"]["trim"] == [16, 105]
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    out = run(blend, SCRIPTS / "apply_body.py", str(tmp_path / "plan.json"), "", "1")
    rep = json.loads(next(l for l in out.splitlines() if l.startswith("DOLLY_BODY ")).split(" ", 1)[1])
    assert rep["frames"] == 72 and rep["end_frame"] == 72
    got = probe(blend, tmp_path, ["L Foot 1"], 1, 72, world=True)
    for a, b in plan["contacts"]["L"]:                       # planted feet stay planted in the world
        seg = got["L Foot 1"][a:b + 1]
        assert max(dist(p, seg[0]) for p in seg) < 0.002
