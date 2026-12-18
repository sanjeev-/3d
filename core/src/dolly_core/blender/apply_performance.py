"""Runs inside Blender on a shot. Apply a performance (lip sync or a face take) to one character and save.

    blender -b shot.blend --python apply_performance.py -- plan.json

plan: {"character": "CHAR • Viktor", "start_frame": 1,
       "face": {"channels": {arkit_name: [value per frame]}, "replace": [names]} | null,
       "head": {"bone": "C Head 1", "rotations": [[3x3 character-space] per frame]} | null,
       "sound": {"path": "//performance/audio/a1/line.wav", "name": "Dialogue • line", "channel": 2} | null}

Keys replace only the frames the performance covers, so a lip-sync pass and a face take can sit side by side, and
anything outside that range stays as it was. Prints DOLLY_PERFORMANCE {json}.
"""
import json
import sys

import bpy
from mathutils import Matrix

plan = json.load(open(sys.argv[sys.argv.index("--") + 1]))
s = bpy.context.scene
start = int(plan.get("start_frame", 1))
report = {"meshes": [], "frames": 0, "head": False, "sound": None}


def fcurves_of(action):
    out = list(getattr(action, "fcurves", []) or [])
    for layer in getattr(action, "layers", []):
        for st in layer.strips:
            for bag in getattr(st, "channelbags", []):
                out += list(bag.fcurves)
    return out


def clear_range(fc, a, b):
    for kp in reversed(list(fc.keyframe_points)):
        if a <= kp.co.x <= b:
            fc.keyframe_points.remove(kp)


coll = bpy.data.collections.get(plan["character"])
if coll is None:
    raise SystemExit(f"no character collection {plan['character']!r}")
objs = list(coll.all_objects)

face = plan.get("face")
if face and face["channels"]:
    n = len(next(iter(face["channels"].values())))
    end = start + n - 1
    report["frames"] = n
    meshes = [o for o in objs if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks]
    if not meshes:
        raise SystemExit(f"{plan['character']} has no ARKit face shape keys (jawOpen); its face can't be driven yet")
    for o in meshes:
        key = o.data.shape_keys
        key.animation_data_create()
        if key.animation_data.action is None:
            key.animation_data.action = bpy.data.actions.new(f"{o.name} • face")
        action = key.animation_data.action
        for name in face.get("replace") or face["channels"]:
            if name not in key.key_blocks:
                continue
            fc = action.fcurve_ensure_for_datablock(key, f'key_blocks["{name}"].value')
            clear_range(fc, start, end)
            vals = face["channels"].get(name)
            if vals is None:
                continue
            for k, v in enumerate(vals):
                kp = fc.keyframe_points.insert(start + k, float(v), options={"FAST"})
                kp.interpolation = "LINEAR"
            fc.update()
        report["meshes"].append(o.name)
    s.frame_end = max(s.frame_end, end)

head = plan.get("head")
if head and head.get("rotations"):
    rig = next((o for o in objs if o.type == "ARMATURE" and head["bone"] in o.data.bones), None)
    if rig is None:
        raise SystemExit(f"no rig with bone {head['bone']!r} in {plan['character']}")
    pb = rig.pose.bones[head["bone"]]
    rest = rig.data.bones[head["bone"]].matrix_local.to_3x3()
    rest_inv = rest.inverted()
    prop = "rotation_quaternion" if pb.rotation_mode == "QUATERNION" else "rotation_euler"
    end = start + len(head["rotations"]) - 1
    if rig.animation_data and rig.animation_data.action:
        for fc in fcurves_of(rig.animation_data.action):
            if fc.data_path == f'pose.bones["{head["bone"]}"].{prop}':
                clear_range(fc, start, end)
    for k, r in enumerate(head["rotations"]):
        local = rest_inv @ Matrix(r) @ rest                  # character-space turn -> the bone's own axes
        if prop == "rotation_quaternion":
            pb.rotation_quaternion = local.to_quaternion()
        else:
            pb.rotation_euler = local.to_euler(pb.rotation_mode)
        pb.keyframe_insert(prop, frame=start + k, group=head["bone"])
    report["head"] = True
    s.frame_end = max(s.frame_end, end)

snd = plan.get("sound")
if snd:
    ed = s.sequence_editor or s.sequence_editor_create()
    strips = getattr(ed, "strips", None) or ed.sequences
    for st in list(strips):
        if st.name == snd["name"]:
            strips.remove(st)
    st = strips.new_sound(snd["name"], snd["path"], int(snd.get("channel", 2)), start)
    report["sound"] = st.name
    s.frame_end = max(s.frame_end, int(st.frame_final_end))

bpy.ops.wm.save_mainfile(compress=True)
print("DOLLY_PERFORMANCE " + json.dumps(report))
