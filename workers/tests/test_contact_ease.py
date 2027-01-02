"""The walk's feet eased into their contacts, proposed on the real base models: the knee pops at the heel strike and
the forefoot slaps gone, the feet still planted, nothing proposed twice."""
import json

import pytest

from dolly_core import contactease
from dolly_worker.blender import run
from dolly_worker.motion import run_contact_ease, sample_motion

from .test_agent import REPO, LocalStore, Recorder

BASES = {t: REPO / f"projects/common/assets/characters/base/base_{t}.blend" for t in ("male", "female")}

ACTION = """
import bpy, json
rig = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones)
print("ACTION " + json.dumps({"rig": rig.animation_data.action.name, "actions": sorted(a.name for a in bpy.data.actions)}))
"""


@pytest.mark.parametrize("kind", ["male", "female"])
def test_the_walk_is_eased_into_each_heel_strike(tmp_path, kind):
    if not BASES[kind].exists():
        pytest.skip("needs the common base models")
    store = LocalStore(tmp_path / "blobs")
    target = f"style/base/{kind}.blend"
    h = store.put_file(BASES[kind])[0]
    before_info, before = sample_motion(BASES[kind], tmp_path / "before")
    found = contactease.strikes(before) + contactease.flats(before)
    rec = Recorder()
    out = run_contact_ease(reporter=rec, store=store, target=target, inputs={target: h})
    print(kind, json.dumps(out))
    if not found:                                     # a walk that lands softly already: nothing is proposed
        assert out["eased"] == 0 and not [d for e, d in rec.events if e == "proposal"]
        return
    item = next(d for e, d in rec.events if e == "proposal")["items"][0]
    assert item["old"] == h and item["new"] != h and item["path"] == target
    assert item["preview_before"] and item["preview_after"]
    m = item["checks"]["motion"]
    assert not [i for i in m["issues"] if i["kind"] == "joint_pop" and "knee" in i["joint"]], m["issues"]
    assert all(f["max_slide_mm"] <= 10 for f in m["feet"].values())          # the plants are still planted
    assert not m["ik_flips"]
    for s in item["checks"]["contact_ease"]["strikes"]:
        assert s["jolt_after"] is not None and s["jolt_after"] < 0.75 * s["jolt"], s
    for f in item["checks"]["contact_ease"]["flats"]:                        # the forefoot lowered, not slapped
        assert f["mm_after"] is not None and f["mm_after"] < 0.6 * f["mm"], f
    assert not [i for i in m["issues"] if i["kind"] == "foot_slap"], m["issues"]
    # the proposed file: the walk is still the rig's action, under its own name, and nothing was added
    new = tmp_path / "new.blend"
    new.write_bytes(store.get_bytes(item["new"]))
    (tmp_path / "action.py").write_text(ACTION)
    info = json.loads(next(l for l in run(new, tmp_path / "action.py").splitlines() if l.startswith("ACTION ")).split(" ", 1)[1])
    old = json.loads(next(l for l in run(BASES[kind], tmp_path / "action.py").splitlines() if l.startswith("ACTION ")).split(" ", 1)[1])
    assert info == old and info["rig"] == before_info["action"]
    # proposing again on the eased walk finds nothing left to ease
    rec2 = Recorder()
    again = run_contact_ease(reporter=rec2, store=store, target=target, inputs={target: item["new"]})
    assert again["eased"] == 0 and not [d for e, d in rec2.events if e == "proposal"], again
