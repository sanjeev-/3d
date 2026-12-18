"""Runs inside Blender. Apply Scene-workspace edits to a scene .blend (DOLLY.md section 7.5) and save it.

    blender -b scene.blend --python apply_scene_edits.py -- edits.json base_sheet.json [--no-save]

Every edit is checked against the Scene sheet it was made on (``base_sheet.json``); if the scene changed underneath
(e.g. you saved from desktop Blender meanwhile), the whole batch is rejected and nothing is written.

Edits:
  {"op": "set_camera", "camera": NAME, "frame": null|int, "location": [x,y,z]?, "rotation_euler": [x,y,z]?, "lens": mm?}
      static camera + frame null: set the values; animated camera (or a frame given): insert keys at that frame
  {"op": "move_mark", "character": COLLECTION, "location": [x,y,z]?, "turn": radians?}
      move the character's anchor (rig) so its mark is at that world position, and/or turn it about its own Z;
      refused if its location is animated
  {"op": "move_cut", "marker": NAME, "frame": int}
      move a camera-bound timeline marker (a cut)
"""
import json
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
edits, base = json.load(open(args[0])), json.load(open(args[1]))
save = "--no-save" not in args
s = bpy.context.scene
r3 = lambda v: [round(x, 3) for x in v]
cams = {c["name"]: c for c in base.get("cameras", [])}
chars = {c["collection"]: c for c in base.get("characters", [])}


class Reject(Exception):
    pass


def location_keyed(obj):
    ad = obj.animation_data
    act = ad.action if ad else None
    if act is None:
        return False
    fcs = list(getattr(act, "fcurves", []) or [])
    for layer in getattr(act, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                fcs.extend(bag.fcurves)
    return any(fc.data_path == "location" for fc in fcs)


def anchor_of(coll_name):
    coll = bpy.data.collections.get(coll_name)
    if coll is None:
        raise Reject(f"no character collection {coll_name!r}")
    objs = list(coll.all_objects)
    return next((o for o in objs if o.type == "ARMATURE"), None) or next((o for o in objs if o.type == "MESH"), None)


def check(e):
    op = e.get("op")
    if op == "set_camera":
        c, o = cams.get(e.get("camera")), bpy.data.objects.get(e.get("camera", ""))
        if not c or not o or o.type != "CAMERA":
            raise Reject(f"camera {e.get('camera')!r} isn't in this scene")
        if not c["web_editable"]:
            raise Reject(f"{o.name} must be edited in Blender ({', '.join(c['edit_in_blender_reasons'])})")
        if e.get("frame") is None:
            if c["move"] == "animated":
                raise Reject(f"{o.name} is animated: edits need a frame to key")
            if r3(o.location) != c["location"] or r3(o.rotation_euler) != c["rotation_euler"] or round(o.data.lens, 2) != c["lens"]:
                raise Reject(f"{o.name} changed since you opened the scene; reopen it")
        return o
    if op == "move_mark":
        c = chars.get(e.get("character"))
        a = anchor_of(e.get("character", ""))
        if not c or a is None:
            raise Reject(f"character {e.get('character')!r} isn't in this scene")
        if a.library:
            raise Reject(f"{c['name']} is linked; move it in Blender (or add a library override)")
        if a.parent:
            raise Reject(f"{c['name']}'s rig is parented; move it in Blender")
        if location_keyed(a):
            raise Reject(f"{c['name']}'s position is animated; move it in Blender")
        if c["mark"] is None or r3(a.matrix_world.translation) != c["mark"]:
            raise Reject(f"{c['name']} moved since you opened the scene; reopen it")
        return a
    if op == "move_cut":
        m = s.timeline_markers.get(e.get("marker", ""))
        if m is None or m.camera is None:
            raise Reject(f"no cut called {e.get('marker')!r}")
        return m
    raise Reject(f"unknown edit {op!r}")


try:
    targets = [check(e) for e in edits]                   # validate everything before touching anything
    applied = []
    for e, t in zip(edits, targets):
        if e["op"] == "set_camera":
            frame = e.get("frame")
            if "location" in e:
                t.location = e["location"]
            if "rotation_euler" in e:
                t.rotation_euler = e["rotation_euler"]
            if "lens" in e:
                t.data.lens = float(e["lens"])
            if frame is not None:
                if "location" in e:
                    t.keyframe_insert("location", frame=frame)
                if "rotation_euler" in e:
                    t.keyframe_insert("rotation_euler", frame=frame)
                if "lens" in e:
                    t.data.keyframe_insert("lens", frame=frame)
        elif e["op"] == "move_mark":
            if "location" in e:
                delta = [n - o for n, o in zip(e["location"], t.matrix_world.translation)]
                t.location = [v + d for v, d in zip(t.location, delta)]
            if e.get("turn"):
                if t.rotation_mode == "QUATERNION":
                    from mathutils import Quaternion
                    t.rotation_quaternion = Quaternion((0, 0, 1), float(e["turn"])) @ t.rotation_quaternion
                elif t.rotation_mode == "AXIS_ANGLE":
                    raise Reject(f"{t.name} uses axis-angle rotation; turn it in Blender")
                else:
                    t.rotation_euler[2] += float(e["turn"])
        elif e["op"] == "move_cut":
            t.frame = int(e["frame"])
        applied.append(e["op"])
    if save:
        bpy.ops.wm.save_mainfile(compress=True)
    print("DOLLY_EDITS " + json.dumps({"ok": True, "applied": applied}))
except Reject as r:
    print("DOLLY_EDITS " + json.dumps({"ok": False, "error": str(r)}))
