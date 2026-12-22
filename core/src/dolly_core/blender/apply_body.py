"""Runs inside Blender on a shot or character file. Key a body-capture plan (dolly_core.retarget) onto a character's rig
and save.

    blender -b file.blend --python apply_body.py -- plan.json [character] [start_frame]

plan: {"kind": "body", "frames": N, "hips_from": "capture" | "file",
       "controls": {bone: {"location": [[x, y, z]] * N, "rotation_quaternion": [[w, x, y, z]] * N}},
       "targets": {"hips": [[x, y, z]] * N, ...}}
character: the CHAR collection in a shot (e.g. "CHAR • Viktor"); empty in a character or base-model file, where the
           rig is the armature that has every control bone.

The controls are the ones the base walk keys (hips, spine 2-3, neck, head, IK targets and poles), so the result is
hand-tunable the same way. Only the channels in the plan are keyed (a waist-up take leaves the legs and the hips'
location alone), and only over the frames the capture covers; anything else stays as it was. When the hips keep the
file's own place (hips_from "file"), the IK targets and poles are moved with them, frame by frame, so the hands stay
where the capture puts them relative to the body. When the capture drives the hips and the rig object itself travels
(the base models' walk keys its location), that travel is cancelled on the hips and IK controls, so the capture's
steps land in the world as performed and planted feet stay planted; the object's keys are untouched. A linked (library) action is copied first, so the library is
never touched. Prints DOLLY_BODY {json}.
"""
import json
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
plan = json.load(open(args[0]))
character = args[1] if len(args) > 1 else ""
start = int(args[2]) if len(args) > 2 else 1
s = bpy.context.scene
controls = plan["controls"]
n = int(plan["frames"])
end = start + n - 1


def fcurves_of(action):
    out = list(getattr(action, "fcurves", []) or [])
    for layer in getattr(action, "layers", []):
        for st in layer.strips:
            for bag in getattr(st, "channelbags", []):
                out += list(bag.fcurves)
    return out


if character:
    coll = bpy.data.collections.get(character)
    if coll is None:
        raise SystemExit(f"no character collection {character!r}")
    objs = list(coll.all_objects)
else:
    objs = list(s.objects)
rigs = [o for o in objs if o.type == "ARMATURE" and all(b in o.data.bones for b in controls)]
if not rigs:
    missing = sorted(controls)
    raise SystemExit(f"{character or 'this file'} has no rig with the body controls ({', '.join(missing[:3])}, ...): "
                     "body capture needs the base models' rig")
rig = rigs[0]
if rig.override_library is None and rig.library is not None:
    raise SystemExit(f"{rig.name} is linked without an override; it can't be keyed")

ad = rig.animation_data or rig.animation_data_create()
action = ad.action
if action is None:
    action = bpy.data.actions.new(f"{rig.name} • body capture")
    ad.action = action
elif action.library is not None or getattr(action, "override_library", None) is not None:
    action = action.copy()                                   # never write into the library's action
    action.name = f"{ad.action.name} • body capture"
    ad.action = action
slot = getattr(ad, "action_slot", None)

# hips that keep the file's place: where the file has them at each frame, against where the plan assumed them
shift = None
if plan.get("hips_from") == "file" and plan.get("targets", {}).get("hips"):
    hb = rig.pose.bones["C Hips 1"]
    shift = []
    for k, assumed in enumerate(plan["targets"]["hips"]):
        s.frame_set(start + k)
        shift.append(hb.head - Vector(assumed))
    s.frame_set(start)

# hips from the capture: the capture's travel is keyed on the bones, so travel of the rig object itself (the base
# models' walk keys the object's location) would add to it and the planted feet would skate. Cancel the object's
# travel since the start frame in armature space, frame by frame; the object's own keys are left as they are.
travel = None
if plan.get("hips_from", "capture") != "file":
    s.frame_set(start)
    w0 = rig.matrix_world.translation.copy()
    to_arm = rig.matrix_world.to_3x3().inverted()
    travel = []
    for k in range(n):
        s.frame_set(start + k)
        travel.append(to_arm @ (w0 - rig.matrix_world.translation))
    s.frame_set(start)
    object_travel = max((rig.matrix_world.to_3x3() @ t).length for t in travel)
    if object_travel < 1e-5:
        travel = None
else:
    object_travel = 0.0

paths = {}
for bone, chans in controls.items():
    pb = rig.pose.bones[bone]
    pb.rotation_mode = "QUATERNION"
    for prop in chans:
        if prop in ("location", "rotation_quaternion"):
            paths[f'pose.bones["{bone}"].{prop}'] = (bone, prop)

# clear the covered range on the channels we key
for fc in fcurves_of(action):
    if fc.data_path in paths:
        for kp in reversed(list(fc.keyframe_points)):
            if start <= kp.co.x <= end:
                fc.keyframe_points.remove(kp)

keyed = 0
for path, (bone, prop) in paths.items():
    size = 4 if prop == "rotation_quaternion" else 3
    vals = controls[bone][prop]
    to_local = rig.data.bones[bone].matrix_local.to_3x3().inverted()           # armature -> the bone's rest axes
    if shift is not None and prop == "location" and bone.startswith("cont_ik_fk"):   # targets, poles
        vals = [list(Vector(v) + to_local @ shift[k]) for k, v in enumerate(vals)]
    if travel is not None and prop == "location" and (bone.startswith("cont_ik_fk") or bone == "C Hips 1"):
        vals = [list(Vector(v) + to_local @ travel[k]) for k, v in enumerate(vals)]
    for i in range(size):
        try:
            fc = action.fcurve_ensure_for_datablock(rig, path, index=i, group_name=bone)
        except TypeError:
            fc = action.fcurve_ensure_for_datablock(rig, path, index=i)
        pts = fc.keyframe_points
        for k, v in enumerate(vals):
            kp = pts.insert(start + k, float(v[i]), options={"FAST"})
            kp.interpolation = "LINEAR"
        fc.update()
        keyed += 1

s.frame_start = min(s.frame_start, start)
s.frame_end = max(s.frame_end, end)
bpy.ops.wm.save_mainfile(compress=True)
print("DOLLY_BODY " + json.dumps({"rig": rig.name, "action": action.name, "controls": sorted(controls), "channels": keyed,
                                  "hips_from": plan.get("hips_from", "capture"), "object_travel_m": round(object_travel, 3),
                                  "frames": n, "start_frame": start, "end_frame": end}))
