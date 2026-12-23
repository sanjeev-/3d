"""Runs inside Blender. Read the director-level Scene sheet out of a scene .blend (DOLLY.md section 7.5):
frame range, cameras (transform, lens, depth of field, keyframes), shots (cuts from camera-bound markers, or one
implicit shot), characters (their rig, mark and clips), sound strips, and the floor plan (XY footprints of the set).

    blender -b scene.blend --python scene_sheet.py -- out.json

The sheet is a view of the .blend, never a second source of truth.
"""
import json
import sys

import bpy
from mathutils import Vector

out = sys.argv[sys.argv.index("--") + 1]
s = bpy.context.scene
fps = s.render.fps / s.render.fps_base
r3 = lambda v: [round(x, 3) for x in v]


def fcurves(action):
    """Every F-curve of an action (Blender 5 layered actions keep them in layers -> strips -> channelbags)."""
    if action is None:
        return []
    found = list(getattr(action, "fcurves", []) or [])
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                found.extend(bag.fcurves)
    return found


def key_summary(idb):
    ad = getattr(idb, "animation_data", None)
    fcs = fcurves(ad.action if ad else None)
    if not fcs:
        return None
    frames = sorted({round(k.co[0]) for fc in fcs for k in fc.keyframe_points})
    return {"action": ad.action.name, "range": [frames[0], frames[-1]] if frames else None,
            "keys": frames if len(frames) <= 60 else None, "key_count": len(frames),
            "paths": sorted({fc.data_path for fc in fcs})[:20]}


def edit_blockers(o):
    reasons = [c.type for c in o.constraints if not c.mute]
    if o.parent:
        reasons.append("parented")
    if o.animation_data and o.animation_data.drivers:
        reasons.append("drivers")
    return reasons


cameras = []
for o in s.objects:
    if o.type != "CAMERA":
        continue
    cam, anim, lens_anim = o.data, key_summary(o), key_summary(o.data)
    dof = cam.dof
    blockers = edit_blockers(o)
    cameras.append({
        "name": o.name, "active": o == s.camera, "location": r3(o.location), "rotation_euler": r3(o.rotation_euler),
        "rotation_mode": o.rotation_mode, "lens": round(cam.lens, 2), "sensor_width": cam.sensor_width,
        "sensor_fit": cam.sensor_fit, "clip": [round(cam.clip_start, 3), round(cam.clip_end, 1)],
        "dof": {"enabled": dof.use_dof, "f_stop": round(dof.aperture_fstop, 2),
                "focus_object": dof.focus_object.name if dof.focus_object else None,
                "focus_bone": getattr(dof, "focus_subtarget", "") or None, "focus_distance": round(dof.focus_distance, 3)},
        "move": "animated" if anim else "static", "keys": anim, "lens_keys": lens_anim,
        "web_editable": not blockers and o.rotation_mode == "XYZ", "edit_in_blender_reasons": blockers
                        + ([f"rotation mode {o.rotation_mode}"] if o.rotation_mode != "XYZ" else []),
    })

markers = sorted((m for m in s.timeline_markers if m.camera), key=lambda m: m.frame)
cuts = [{"frame": m.frame, "camera": m.camera.name, "marker": m.name} for m in markers]
if not cuts and s.camera:
    cuts = [{"frame": s.frame_start, "camera": s.camera.name, "implicit": True}]
shots = [{"camera": c["camera"], "start": c["frame"], "end": (cuts[i + 1]["frame"] - 1) if i + 1 < len(cuts) else s.frame_end,
          "implicit": c.get("implicit", False)} for i, c in enumerate(cuts)]


def character_collections():
    """Characters are top-level collections named 'CHAR • <name>' (the project convention), or collections linked
    from a characters/ library file."""
    for c in s.collection.children:
        lib = c.library.filepath if c.library else ""
        if c.name.upper().startswith("CHAR") or "/characters/" in lib.replace("\\", "/"):
            yield c


characters, char_objects = [], set()
for coll in character_collections():
    objs = list(coll.all_objects)
    char_objects.update(o.name for o in objs)
    rigs = [o for o in objs if o.type == "ARMATURE"]
    rig = rigs[0] if rigs else None
    anchor = rig or next((o for o in objs if o.type == "MESH"), None)
    clips = []
    if rig and rig.animation_data:
        ad = rig.animation_data
        if ad.action:
            ks = key_summary(rig)
            clips.append({"kind": "action", "name": ad.action.name, "range": ks["range"] if ks else None})
        for t in ad.nla_tracks:
            for st in t.strips:
                clips.append({"kind": "nla", "track": t.name, "name": st.name, "action": st.action.name if st.action else None,
                              "range": [round(st.frame_start), round(st.frame_end)], "muted": st.mute})
    shape_anim = sorted(o.name for o in objs if o.type == "MESH" and o.data.shape_keys and o.data.shape_keys.animation_data
                        and (o.data.shape_keys.animation_data.action or len(o.data.shape_keys.animation_data.nla_tracks)))
    name = coll.name.split("•")[-1].strip() if "•" in coll.name else coll.name.replace("CHAR", "").strip(" _-")
    characters.append({"collection": coll.name, "name": name or coll.name, "rig": rig.name if rig else None,
                       "source": "linked" if coll.library else ("override" if coll.override_library else "local"),
                       "library": coll.library.filepath if coll.library else None,
                       "mark": r3(anchor.matrix_world.translation) if anchor else None,
                       "clips": clips, "face_animation": shape_anim})

sound = []
if s.sequence_editor:
    for st in s.sequence_editor.strips_all:
        if st.type == "SOUND":
            sound.append({"name": st.name, "file": st.sound.filepath if st.sound else None, "channel": st.channel,
                          "start": st.frame_final_start, "end": st.frame_final_end, "muted": st.mute})

# floor plan: XY footprints of the set (everything that isn't a character, camera or light), floors/backdrops flagged
footprints = []
meshes = [o for o in s.objects if o.type == "MESH" and o.name not in char_objects and not o.hide_render]
sizes = sorted(max(o.dimensions) for o in meshes) or [1.0]
median = sizes[len(sizes) // 2] or 1.0
for o in meshes:
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    xs, ys, zs = [p.x for p in pts], [p.y for p in pts], [p.z for p in pts]
    flat = max(o.dimensions) > 4 * median and min(o.dimensions) < 0.02 * max(o.dimensions)
    footprints.append({"name": o.name, "min": [round(min(xs), 2), round(min(ys), 2)], "max": [round(max(xs), 2), round(max(ys), 2)],
                       "z": [round(min(zs), 2), round(max(zs), 2)], "floor": flat, "linked": bool(o.library)})

# animation clips in this file a character could use: actions that move bones (body clips, mocap takes, walks)
actions = []
for a in bpy.data.actions:
    fcs = fcurves(a)
    if not any(fc.data_path.startswith("pose.bones") for fc in fcs):
        continue
    frames = sorted({round(k.co[0]) for fc in fcs for k in fc.keyframe_points})
    actions.append({"name": a.name, "range": [frames[0], frames[-1]] if frames else None, "users": a.users})

sheet = {
    "scene": s.name, "actions": actions, "fps": fps, "frame_range": [s.frame_start, s.frame_end],
    "resolution": [s.render.resolution_x, s.render.resolution_y], "engine": s.render.engine,
    "libraries": [l.filepath for l in bpy.data.libraries],
    "cameras": cameras, "shots": shots, "characters": characters, "sound": sound,
    "plan": {"objects": footprints},
}
json.dump(sheet, open(out, "w"), indent=1)
print("DOLLY_SHEET_OK", len(cameras), len(characters))
