"""A camera set-up from the script's shot mark, proposed on sh010 (real Blender): measured, framed, placed on a copy."""
import json

import pytest

from dolly_core import camera as cm
from dolly_worker.blender import SCRIPTS, BlenderError, run
from dolly_worker.shot import run_shot_camera

from .test_agent import LocalStore, Recorder
from .test_body import ROOT, SHOT, staged

PROBE = """
import bpy, json
c = bpy.context.scene.camera
print("PROBE " + json.dumps({"name": c.name, "location": list(c.location), "lens": c.data.lens}))
"""


CRATE = """
import bpy
s = bpy.context.scene
rig = next(o for c in bpy.data.collections if c.name == "CHAR • Viktor" for o in c.all_objects if o.type == "ARMATURE")
eyes = (rig.matrix_world @ rig.pose.bones["L EyeA 1"].head + rig.matrix_world @ rig.pose.bones["R EyeA 1"].head) / 2
at = s.camera.matrix_world.translation.lerp(eyes, 0.5)
bpy.ops.mesh.primitive_cube_add(size=0.15, location=at)
bpy.context.active_object.name = "Test_Crate"
bpy.ops.wm.save_mainfile()
"""


def _inputs(store):
    return {p: store.put_file(ROOT / p)[0] for p in (SHOT, "settings/lounge/lounge.blend", "characters/viktor/viktor.blend")
            if (ROOT / p).exists()}


@staged
def test_a_medium_wide_low_on_viktor_is_proposed_on_the_shot_camera(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = _inputs(store)
    rec = Recorder()
    out = run_shot_camera(reporter=rec, store=store, target=SHOT, inputs=inputs, mark=cm.read_mark("MEDIUM WIDE, LOW", ["Viktor"]))
    item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
    assert item["old"] == inputs[SHOT] and item["new"] != item["old"] and item["preview_before"] and item["preview_after"]
    assert "medium wide · low angle · on Viktor" in item["summary"] and out["created"] is False
    assert any(s.startswith("guess: ") for s in item["steps"])                 # he's not named in the words: marked as a guess
    plan = out["plan"]
    assert plan["lens"] == 35.0 and plan["location"][2] < plan["aim"][2]       # looking up
    (tmp_path / "probe.py").write_text(PROBE)
    store.materialize({p: h for p, h in inputs.items() if p != SHOT}, tmp_path)   # libraries beside it, as in the project
    (tmp_path / SHOT).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / SHOT).write_bytes(store.get_bytes(item["new"]))
    got = json.loads(next(l for l in run(tmp_path / SHOT, tmp_path / "probe.py").splitlines() if l.startswith("PROBE ")).split(" ", 1)[1])
    assert got["lens"] == pytest.approx(35.0) and got["location"] == pytest.approx(plan["location"], abs=1e-3)
    # what's between the lens and him: the low angle's table edge crosses the left of the frame, not Viktor
    # (renders checked 2026-12-23), so nothing is in the way, and the card says so
    sl = item["checks"]["sightlines"]
    assert sl["hits"] == {"Viktor": []} and sl["blocked"] == [], sl
    assert "nothing between the lens and Viktor" in item["steps"]
    # put a crate between the lens and his face on the proposed file: it's named, and the camera isn't moved
    (tmp_path / "crate.py").write_text(CRATE)
    run(tmp_path / SHOT, tmp_path / "crate.py")
    m = tmp_path / "measure.json"
    run(tmp_path / SHOT, SCRIPTS / "shot_camera.py", "measure", str(m))
    (tmp_path / "subjects.json").write_text('["Viktor"]')
    run(tmp_path / SHOT, SCRIPTS / "shot_camera.py", "sightlines", str(tmp_path / "sl.json"), str(m), str(tmp_path / "subjects.json"))
    hits = json.loads((tmp_path / "sl.json").read_text())
    assert cm.blockers(hits) == ["the test crate covers Viktor's face"], hits


@staged
def test_an_insert_isnt_framed_from_the_words(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    with pytest.raises(BlenderError, match="insert"):
        run_shot_camera(reporter=Recorder(), store=store, target=SHOT, inputs=_inputs(store),
                        mark=cm.read_mark("INSERT - THE ENVELOPE", ["Viktor"]))
