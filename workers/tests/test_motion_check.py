"""Motion check on the real rig: the base walk and a synthetic walk keyed by apply_body (planted feet that don't slide)."""
import json

import numpy as np
import pytest

from dolly_core import motioncheck as mc
from dolly_core import retarget as rt
from dolly_worker.blender import SCRIPTS, run, run_empty
from dolly_worker.motion import motion_check, rig_body, sample_motion
from dolly_worker.performance import run_retarget

from .test_agent import LocalStore, Recorder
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
    assert r["hands_in_body"] == [], r["hands_in_body"]           # the arms swing clear of the body
    assert r["stiff"] == [], r["stiff"]                           # every joint moves as it walks


HOLD_ARM = """
import bpy
s = bpy.context.scene
rig = next(o for o in s.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones)
chest = rig.pose.bones["C Spine 3"]
target = rig.pose.bones["cont_ik_fk_L UpperArm 1.003"]      # the left hand's IK target (parented to nothing)
a, b = (int(f) for f in rig.animation_data.action.frame_range)
s.frame_set(a)
rel = chest.matrix.inverted() @ target.matrix               # where the hand sits against the chest at the start
for f in range(a, b + 1):                                   # ... held there all walk: the left arm doesn't swing
    s.frame_set(f)
    target.matrix = chest.matrix @ rel
    bpy.context.view_layer.update()
    target.keyframe_insert("location", frame=f)
    target.keyframe_insert("rotation_quaternion" if target.rotation_mode == "QUATERNION" else "rotation_euler", frame=f)
bpy.ops.wm.save_mainfile()
print("DOLLY_HELD_ARM", a, b)
"""


@staged
def test_an_arm_that_doesnt_swing_is_named(tmp_path):
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    (tmp_path / "hold.py").write_text(HOLD_ARM)
    assert "DOLLY_HELD_ARM" in run(blend, tmp_path / "hold.py")
    r = motion_check(blend, tmp_path / "m")
    stiff = [i for i in r["issues"] if i["kind"] == "stiff_joint"]
    assert [i["joint"] for i in stiff] == ["L shoulder"], (r["issues"], r["stiff"])
    a, b = stiff[0]["frames"]
    assert b - a >= 48 and "left arm doesn't swing" in stiff[0]["text"], stiff[0]      # most of the walk


@staged
def test_the_body_parts_are_sized_from_the_mesh(tmp_path):
    """The torso (two capsules) and the thighs, from the base male's mesh: about a person's size."""
    from dolly_worker.motion import sample_motion
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    info, samples = sample_motion(blend, tmp_path / "m", max_frames=4)
    parts = {(b["part"], b["from"]): b for b in samples["body"]}
    assert set(parts) == {("torso", "hips"), ("torso", "chest"), ("L thigh", "L hip"), ("R thigh", "R hip")}
    for (part, _), b in parts.items():
        assert 0.04 < b["half_depth"] < 0.3 and 0.04 < b["half_width"] < 0.3 and max(map(abs, b["center"])) < 0.05, b
    assert 0.1 < parts["torso", "hips"]["half_width"] < 0.25 and parts["L thigh", "L hip"]["half_width"] < 0.12
    assert all(len(samples["joints"][f"{s} {k}"]) == 4 for s in "LR" for k in ("thumb", "index", "pinky"))


CROSS_ARM = """
import bpy
from mathutils import Matrix, Vector
s = bpy.context.scene
rig = next(o for o in s.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones)
pb = rig.pose.bones["cont_ik_fk_L UpperArm 1.003"]
hand = rig.pose.bones["L Hand 1"]
for f in range(40, 53):                                   # the left wrist pushed into the middle of the belly, 40-52
    s.frame_set(f)
    hips = rig.matrix_world @ rig.pose.bones["C Hips 1"].head
    chest = rig.matrix_world @ rig.pose.bones["C Spine 3"].head
    want = hips + (chest - hips) * 0.5
    for _ in range(4):                                    # the target sits off the wrist: move it until the wrist is there
        got = rig.matrix_world @ hand.head
        m = pb.matrix.copy()
        m.translation = m.translation + rig.matrix_world.inverted().to_3x3() @ (want - got)
        pb.matrix = m
        bpy.context.view_layer.update()
    pb.keyframe_insert("location", frame=f)
    print("WRIST", f, tuple(round(c, 3) for c in rig.matrix_world @ hand.head), tuple(round(c, 3) for c in want))
bpy.ops.wm.save_mainfile()
print("DOLLY_CROSSED")
"""


@staged
def test_a_hand_keyed_into_the_belly_is_named(tmp_path):
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    (tmp_path / "cross.py").write_text(CROSS_ARM)
    assert "DOLLY_CROSSED" in run(blend, tmp_path / "cross.py")
    r = motion_check(blend, tmp_path / "m", first=1, last=80)
    hits = [i for i in r["issues"] if i["kind"] == "hand_in_body"]
    assert [h["joint"] for h in hits] == ["L wrist"], r["issues"]
    a, b = hits[0]["frames"]
    assert a <= 42 and b >= 50 and b <= 56 and "left hand inside the torso" in hits[0]["text"]
    assert r["hands_in_body"][0]["part"] == "torso" and hits[0]["value"] > 40          # mm deep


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


def _keyed_walk(tmp_path, hold_object: bool, capture_fps: float = 24, cap: dict | None = None, **options):
    sk = rt.rig_skeleton()
    cap = cap or rt.synthetic_capture(sk, "walk", seconds=4, fps=capture_fps)[0]
    plan = rt.retarget(cap, sk, fps=24, **options)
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
@pytest.mark.parametrize("capture_fps", [24, 30])
@pytest.mark.parametrize("hold_object", [True, False], ids=["still rig", "travelling base rig"])
def test_a_keyed_walk_has_no_pops(tmp_path, hold_object, capture_fps):
    """Each foot used to snap as it lifted off (a knee 18-24 degrees in one frame, the foot 30-38 mm off its path,
    2026-12-22), and a foot that landed flat on a straight leg popped the knee 14-16 degrees (2026-12-23). The walk
    lands on its heel now and the heel is held while the toes come down: no pop anywhere, landing or lifting off."""
    plan, r = _keyed_walk(tmp_path, hold_object=hold_object, capture_fps=capture_fps)     # 30 fps: resampled to 24
    pops = [i for i in r["issues"] if i["kind"] in ("position_pop", "joint_pop", "ik_flip")]
    assert not pops, (pops, r["issues"])
    for s in "LR":
        assert r["feet"][s]["max_slide_mm"] <= 1.5, r["feet"][s]       # heel and ball through strike, plant and roll


@staged
@pytest.mark.parametrize("hands_off_body", [True, False], ids=["kept off", "not kept off"])
def test_a_hand_on_the_belly_is_kept_out_of_the_rigs_body(tmp_path, hands_off_body):
    """A performer slimmer than the rig rests a hand on the belly: keyed as captured, the rig's hand goes inside its
    torso (the motion check, from the mesh, names it); kept off the body, it doesn't. The base male's belly is about
    4.5 cm slimmer than the skeleton's estimate (2027-01-01), so the capture aims 8 cm under the estimate: about 4 cm
    inside the mesh."""
    cap = rt.synthetic_hand_on_belly(rt.rig_skeleton(), inside=0.08)
    plan, r = _keyed_walk(tmp_path, hold_object=True, cap=cap, hands_off_body=hands_off_body)
    inside = [i for i in r["issues"] if i["kind"] == "hand_in_body"]
    if hands_off_body:
        assert plan["report"]["hands_kept_off_body_frames"]["L"] > 30
        assert r["hands_in_body"] == [] and not inside, r["hands_in_body"]
    else:
        assert "L wrist" in [i["joint"] for i in inside] and r["hands_in_body"][0]["part"] == "torso", r["issues"]
        assert all(h["hand"] == "L" for h in r["hands_in_body"]) and max(i["value"] for i in inside) > 30   # mm deep


@staged
@pytest.mark.parametrize("toes_clear", [True, False], ids=["kept off the floor", "not kept off"])
def test_a_shuffle_keyed_onto_the_rig_is_lifted_off_the_floor(tmp_path, toes_clear):
    """A performer who shuffles (the ankles rise 3 mm mid-swing): keyed as captured, the rig's toes drag along the
    floor (the motion check names it); kept off the floor, they clear it, and the planted feet still don't slide."""
    cap = rt.synthetic_capture(rt.rig_skeleton(), "walk", seconds=4, fps=24, step_height=0.003)[0]
    plan, r = _keyed_walk(tmp_path, hold_object=True, cap=cap, toes_clear=toes_clear)
    drags = [i for i in r["issues"] if i["kind"] == "toe_drag"]
    if toes_clear:
        assert min(plan["report"]["toes_lifted_frames"].values()) > 0
        assert not drags and all(f["drags"] == [] for f in r["feet"].values()), r["issues"]
        assert all(f["max_slide_mm"] <= 10 for f in r["feet"].values())
    else:
        assert drags and {i["joint"] for i in drags} <= {"L foot", "R foot"}, r["issues"]


@staged
def test_the_rigs_body_is_measured_at_rest_in_armature_space(tmp_path):
    """The base male's torso and thighs, for the retarget: in its armature space (the skeleton's units), slimmer than
    the skeleton's estimate; and Viktor's, linked into sh010, by his collection."""
    parts, why = rig_body(ROOT / BASE, tmp_path / "b")
    assert not why and [(p["part"], p["from"]) for p in parts] == [("torso", "hips"), ("torso", "chest"),
                                                                   ("L thigh", "L hip"), ("R thigh", "R hip")]
    est = rt.body_capsules(rt._Rig(rt.rig_skeleton()))
    belly, guess = parts[0], est[0]
    assert 0.04 < belly["half_depth"] < guess["half_depth"] - 0.015, (belly, guess)      # the mesh is slimmer
    assert 0.08 < belly["half_width"] < 0.16 and abs(belly["center"][0]) < 0.02
    viktor, why = rig_body(ROOT / "scenes/sh010/sh010.blend", tmp_path / "v", "CHAR • Viktor")
    assert not why and len(viktor) == 4


def _above(p, J, part):
    """Per frame, how far (m) point p is above a body part's surface (negative: inside), as motioncheck sizes it."""
    a, b = J[part["from"]], J[part["to"]]
    u = b - a
    L = np.linalg.norm(u, axis=1)
    u = u / L[:, None]
    t = np.einsum("ij,ij->i", p - a, u)
    d = p - (a + u * t[:, None])
    x = J[part["across"][1]] - J[part["across"][0]]
    x = x - u * np.einsum("ij,ij->i", x, u)[:, None]
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    y = np.cross(u, x)
    dx, dy = np.einsum("ij,ij->i", d, x) - part["center"][0], np.einsum("ij,ij->i", d, y) - part["center"][1]
    r = np.hypot(dx, dy)
    return r - r / np.sqrt((dx / part["half_width"]) ** 2 + (dy / part["half_depth"]) ** 2)


@staged
@pytest.mark.parametrize("from_mesh", [True, False], ids=["the mesh's body", "the skeleton's estimate"])
def test_a_hand_on_the_belly_rests_on_the_real_body(tmp_path, from_mesh):
    """Make keyframes (run_retarget) with the base male's file: the hand is kept off the body its mesh has, so it rests
    on the belly (above it, less than 4 cm off); from the skeleton's estimate it hovers in front of it."""
    store = LocalStore(tmp_path / "blobs")
    cap_path = "scenes/x/performance/reference/a1/capture.json"
    inputs = {cap_path: store.put_bytes(json.dumps(rt.synthetic_hand_on_belly(rt.rig_skeleton(), inside=0.08)).encode()),
              BASE: store.put_file(ROOT / BASE)[0]}
    out = run_retarget(reporter=Recorder(), store=store, capture=cap_path, inputs=inputs, fps=24, rig=rt.rig_skeleton(),
                       blend=BASE if from_mesh else "")
    assert out["report"]["body_from"] == ("mesh" if from_mesh else "skeleton") and out["report"]["hands_kept_off_body_frames"]["L"] > 20
    blend = tmp_path / "male.blend"
    blend.write_bytes((ROOT / BASE).read_bytes())
    (tmp_path / "hold.py").write_text(HOLD_OBJECT)
    run(blend, tmp_path / "hold.py")
    (tmp_path / "plan.json").write_bytes(store.get_bytes(out["plan"]))
    run(blend, SCRIPTS / "apply_body.py", str(tmp_path / "plan.json"), "", "1")
    info, samples = sample_motion(blend, tmp_path / "m", first=1, last=out["frames"])
    res = mc.check(samples)
    J = {k: np.array(v) for k, v in samples["joints"].items()}
    gap = _above(J["L wrist"], J, samples["body"][0])[50:74]            # held on the belly (captured frames 60-95)
    if from_mesh:
        assert not [i for i in res["issues"] if i["kind"] == "hand_in_body"], res["issues"]
        assert gap.min() > 0 and gap.max() < 0.04, gap.round(3).tolist()
    else:
        assert gap.min() > 0.05, gap.round(3).tolist()                  # floating in front of the belly


@staged
def test_a_file_without_a_rig_is_skipped_not_failed(tmp_path):
    empty = tmp_path / "empty.blend"
    (tmp_path / "save.py").write_text(f"import bpy\nbpy.ops.wm.save_as_mainfile(filepath={str(empty)!r})\n")
    run_empty(tmp_path / "save.py")
    r = motion_check(empty, tmp_path / "m")
    assert r["skipped"].startswith("no rig")


@staged
def test_every_character_in_a_shot_is_measured_with_its_sheet(tmp_path):
    """derive.scene measures each CHAR collection over the shot's range (sh010: Viktor, seated, so his feet stay put)."""
    from dolly_worker.blender import SCRIPTS
    from dolly_worker.scene import motion_by_character
    from .test_agent import Recorder
    shot = ROOT / "scenes/sh010/sh010.blend"
    sheet_path = tmp_path / "sheet.json"
    run(shot, SCRIPTS / "scene_sheet.py", str(sheet_path))
    sheet = json.loads(sheet_path.read_text())
    motion = motion_by_character(Recorder(), shot, tmp_path, sheet)
    assert set(motion) == {c["collection"] for c in sheet["characters"]}
    v = motion["CHAR • Viktor"]
    assert not v.get("skipped"), v
    assert v["frames"] == sheet["frame_range"] and not [i for i in v["issues"] if i["kind"] == "foot_slide"], v["issues"]
    assert v["eyes"] is not None                                  # his face is measured too (blinks, stare)
    # his right hand rests on his thigh (the thumb pressing in): not inside it (seen on renders, 2026-12-24)
    assert v["hands_in_body"] is not None and not [h for h in v["hands_in_body"] if h["hand"] == "R"], v["hands_in_body"]
