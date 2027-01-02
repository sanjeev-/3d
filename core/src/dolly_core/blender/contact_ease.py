"""Runs inside Blender on a base model or a character file: read the walk's foot controllers, or re-key them with a
plan from dolly_core.contactease (the approach to each heel strike eased, so the knee doesn't pop at contact).

    blender -b file.blend --python contact_ease.py -- read out.json
    blender -b file.blend --python contact_ease.py -- apply plan.json

read: the walk (the rig's action, else the file's first body action, as the motion check picks it) and each foot
controller's location and rotation as they evaluate on every frame of it. Writes {"rig", "action", "first", "last",
"controls": {side: {"bone", "first", "location": [...], "rotation_quaternion": [...]}}} and changes nothing.
apply: plan {"action", "bones": {bone: {"frames": [...], "location": [[x, y, z], ...], "rotation_quaternion": [...]}}}:
each value keyed on its frame in the walk's action (replacing the key there, with the interpolation of the key
before it), then the file is saved. Nothing else changes. Prints DOLLY_CONTACT_EASE {json}.
"""
import json
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
mode, path = args[0], args[1]
s = bpy.context.scene
SIDES = ("L", "R")
CHANNELS = {"location": 3, "rotation_quaternion": 4}


def foot(side):
    return f"cont_ik_fk_{side} Thigh 1.003"        # dolly_core.retarget.foot_target


def fcurves(action):
    try:
        return list(action.fcurves)
    except AttributeError:                           # layered actions (Blender 5)
        out = []
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    out += list(bag.fcurves)
        return out


def body_action(rig):
    ad = rig.animation_data
    if ad and ad.action:
        return ad.action
    return next((a for a in bpy.data.actions if not a.name.endswith("motion test")
                 and any(fc.data_path.startswith("pose.bones") for fc in fcurves(a))), None)


def main():
    rig = next((o for o in s.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones), None)
    if rig is None:
        return {"skipped": "no rig with the base models' bones (C Hips 1)"}
    if mode == "apply":
        plan = json.load(open(path))
        action = bpy.data.actions.get(plan["action"])
    else:
        action = body_action(rig)
    if action is None:
        return {"skipped": "no walk on this rig"}
    if action.library is not None:
        return {"skipped": f"the walk “{action.name}” is linked from another file"}
    curves = {(fc.data_path, fc.array_index): fc for fc in fcurves(action)}
    a, b = (int(round(x)) for x in action.frame_range)
    if mode == "read":
        controls = {}
        for side in SIDES:
            bone = foot(side)
            if bone not in rig.pose.bones:
                continue
            c = {"bone": bone, "first": a}
            for ch, n in CHANNELS.items():
                fcs = [curves.get((f'pose.bones["{bone}"].{ch}', i)) for i in range(n)]
                if all(fcs):
                    c[ch] = [[round(fc.evaluate(f), 6) for fc in fcs] for f in range(a, b + 1)]
            if "location" in c:
                controls[side] = c
        json.dump({"rig": rig.name, "action": action.name, "first": a, "last": b, "controls": controls}, open(path, "w"))
        return {"rig": rig.name, "action": action.name, "frames": [a, b], "controls": sorted(controls)}
    keyed = 0
    for bone, chans in plan["bones"].items():
        for ch, vals in chans.items():
            if ch not in CHANNELS:
                continue
            for i in range(CHANNELS[ch]):
                fc = curves.get((f'pose.bones["{bone}"].{ch}', i))
                if fc is None:
                    continue
                for f, v in zip(chans["frames"], vals):
                    before = [k for k in fc.keyframe_points if k.co[0] < f - 1e-3]
                    kp = fc.keyframe_points.insert(f, float(v[i]), options={"REPLACE"})
                    kp.interpolation = before[-1].interpolation if before else "LINEAR"
                    keyed += 1
                fc.update()
    bpy.ops.wm.save_mainfile(compress=True)
    return {"rig": rig.name, "action": action.name, "keys": keyed}


print("DOLLY_CONTACT_EASE " + json.dumps(main()))
