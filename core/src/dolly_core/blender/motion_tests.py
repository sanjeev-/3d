"""Runs inside Blender on a base model or a character file. Add motion tests (dolly_core.motiontests: a turn in place,
a talk) as new actions next to the file's walk, and save. The walk and the rig's current action are never touched.

    blender -b file.blend --python motion_tests.py -- plan.json

plan: {"tests": {key: {"action": "Zen • turn in place — motion test", "frames": N,
                       "body": {"controls": {bone: {"location": [[x, y, z]] * N, "rotation_quaternion": [[w, x, y, z]] * N}}},
                       "face": {arkit_name: [value per frame]} | null}}}

Each test is its own action on the rig (the controls the walk keys, frames 1..N, the rig object held where the walk
starts), kept with a fake user so it stays in the file unassigned; a talk's face keys go in a second action, named
after the body's with " (face)", on the face meshes' shape keys (one slot per mesh). A test already in the file under
the same name is replaced, so proposing the tests again never piles up copies. Afterwards every rig and mesh has the
action it had before. Prints DOLLY_MOTION_TESTS {json}.
"""
import json
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
plan = json.load(open(args[0]))
FACE_SUFFIX = " (face)"
s = bpy.context.scene
tests = plan["tests"]
controls = set()
for t in tests.values():
    controls |= set(t["body"]["controls"])

rigs = [o for o in s.objects if o.type == "ARMATURE" and all(b in o.data.bones for b in controls)]
if not rigs:
    raise SystemExit("this file has no rig with the body controls (C Hips 1, ...): motion tests need the base models' rig")
rig = rigs[0]
if rig.library is not None and rig.override_library is None:
    raise SystemExit(f"{rig.name} is linked without an override; it can't be keyed")
ad = rig.animation_data or rig.animation_data_create()
keep_action, keep_slot = ad.action, getattr(ad, "action_slot", None)

# where the rig stands: the object's place at the start of its own animation (the walk keys its travel)
first = int(keep_action.frame_range[0]) if keep_action else s.frame_start
s.frame_set(first)
home = rig.location.copy()
faces = [o for o in s.objects if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks
         and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)] or \
        [o for o in s.objects if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks]


def fresh(name):
    old = bpy.data.actions.get(name)
    if old is not None and old.library is None:
        bpy.data.actions.remove(old)
    a = bpy.data.actions.new(name)
    a.use_fake_user = True
    return a


def curve(action, idb, path, index, group):
    try:
        return action.fcurve_ensure_for_datablock(idb, path, index=index, group_name=group)
    except TypeError:
        return action.fcurve_ensure_for_datablock(idb, path, index=index)


report = {"rig": rig.name, "kept": keep_action.name if keep_action else "", "tests": {}}
for key, t in tests.items():
    n = int(t["frames"])
    act = fresh(t["action"])
    ad.action = act
    channels = 0
    for bone, chans in t["body"]["controls"].items():
        rig.pose.bones[bone].rotation_mode = "QUATERNION"
        for prop, vals in chans.items():
            if prop not in ("location", "rotation_quaternion"):
                continue
            for i in range(4 if prop == "rotation_quaternion" else 3):
                fc = curve(act, rig, f'pose.bones["{bone}"].{prop}', i, bone)
                for k, v in enumerate(vals[:n]):
                    kp = fc.keyframe_points.insert(1 + k, float(v[i]), options={"FAST"})
                    kp.interpolation = "LINEAR"
                fc.update()
                channels += 1
    for i in range(3):                                   # the rig stays where it stands (no travel from the walk)
        fc = curve(act, rig, "location", i, "Object Transforms")
        for f in (1, n):
            fc.keyframe_points.insert(f, float(home[i]), options={"FAST"}).interpolation = "CONSTANT"
        fc.update()
    info = {"action": act.name, "frames": n, "channels": channels, "face_meshes": []}
    face = t.get("face")
    if face and faces:
        fact = fresh(t["action"] + FACE_SUFFIX)
        for o in faces:
            sk = o.data.shape_keys
            kad = sk.animation_data or sk.animation_data_create()
            prev, prev_slot = kad.action, getattr(kad, "action_slot", None)
            kad.action = fact
            for name, vals in face.items():
                if name not in sk.key_blocks:
                    continue
                fc = curve(fact, sk, f'key_blocks["{name}"].value', 0, "Face")
                for k, v in enumerate(vals[:n]):
                    kp = fc.keyframe_points.insert(1 + k, float(v), options={"FAST"})
                    kp.interpolation = "LINEAR"
                fc.update()
            kad.action = prev
            if prev is not None and prev_slot is not None:
                kad.action_slot = prev_slot
            info["face_meshes"].append(o.name)
        info["face_action"] = fact.name
    report["tests"][key] = info

ad.action = keep_action
if keep_action is not None and keep_slot is not None:
    ad.action_slot = keep_slot
s.frame_set(first)
bpy.ops.wm.save_mainfile(compress=True)
print("DOLLY_MOTION_TESTS " + json.dumps(report))
