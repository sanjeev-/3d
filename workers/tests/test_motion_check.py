"""Motion check on the real rig: the base walk and a synthetic walk keyed by apply_body (planted feet that don't slide)."""
import json

import pytest

from dolly_core import retarget as rt
from dolly_worker.blender import SCRIPTS, run, run_empty
from dolly_worker.motion import motion_check

from .test_body import BASE, ROOT, staged


@staged
def test_the_base_walk_is_measured(tmp_path):
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    r = motion_check(blend, tmp_path / "m")
    assert not r.get("skipped"), r
    assert r["frames"] == [1, 109] and r["action"].startswith("Zen")
    for s in "LR":
        assert len(r["feet"][s]["contacts"]) >= 3          # three cycles: each foot plants at least three times
        assert r["feet"][s]["max_slide_mm"] < 10           # the heel and ball stay put while planted
    assert r["ik_flips"] == [] and r["hips"]["net_m"] > 2.0 and 0.3 < r["hips"]["speed_m_s"] < 1.0
    assert set(r["joints"]) == {"L knee", "R knee", "L elbow", "R elbow"} and r["summary"]


HOLD_OBJECT = """
import bpy
rig = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones)
a = rig.animation_data.action
fcs = list(getattr(a, "fcurves", []) or [])
for layer in getattr(a, "layers", []):
    for st in layer.strips:
        for bag in getattr(st, "channelbags", []):
            fcs += list(bag.fcurves)
for fc in fcs:
    if not fc.data_path.startswith("pose.bones"):
        for kp in list(fc.keyframe_points)[::-1]:
            fc.keyframe_points.remove(kp)
rig.location = (0, 0, 0)
bpy.ops.wm.save_mainfile()
print("DOLLY_HELD")
"""


def _keyed_walk(tmp_path, hold_object: bool):
    sk = rt.rig_skeleton()
    cap, _ = rt.synthetic_capture(sk, "walk", seconds=4, fps=24)
    plan = rt.retarget(cap, sk, fps=24)
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    if hold_object:
        (tmp_path / "hold.py").write_text(HOLD_OBJECT)
        run(blend, tmp_path / "hold.py")
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    run(blend, SCRIPTS / "apply_body.py", str(tmp_path / "plan.json"), "", "1")
    return plan, motion_check(blend, tmp_path / "m", first=1, last=plan["frames"])


@staged
def test_a_synthetic_walk_keyed_onto_a_still_rig_has_no_slide(tmp_path):
    plan, r = _keyed_walk(tmp_path, hold_object=True)
    assert r["frames"] == [1, plan["frames"]]
    assert not [i for i in r["issues"] if i["kind"] in ("foot_slide", "ik_flip")], r["issues"]
    for s in "LR":
        assert r["feet"][s]["max_slide_mm"] < 3 and len(r["feet"][s]["contacts"]) >= len(plan["contacts"][s]) - 1


@staged
def test_a_synthetic_walk_keyed_onto_the_travelling_base_rig_has_no_slide(tmp_path):
    """The base file's walk moves the rig object (object-level location keys); apply_body cancels that travel when the
    capture drives the hips, so the planted feet don't skate (found by this check, 2026-12-22)."""
    plan, r = _keyed_walk(tmp_path, hold_object=False)
    assert not [i for i in r["issues"] if i["kind"] in ("foot_slide", "ik_flip")], r["issues"]
    for s in "LR":
        assert r["feet"][s]["max_slide_mm"] < 3 and len(r["feet"][s]["contacts"]) >= len(plan["contacts"][s]) - 1
    assert r["hips"]["net_m"] > 2.0                    # it still walks: the capture's own travel


@staged
def test_a_file_without_a_rig_is_skipped_not_failed(tmp_path):
    empty = tmp_path / "empty.blend"
    (tmp_path / "save.py").write_text(f"import bpy\nbpy.ops.wm.save_as_mainfile(filepath={str(empty)!r})\n")
    run_empty(tmp_path / "save.py")
    r = motion_check(empty, tmp_path / "m")
    assert r["skipped"].startswith("no rig")
