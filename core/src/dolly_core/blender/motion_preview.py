"""Runs inside Blender. Render the file's motion as a short PNG sequence, for before/after videos of a proposed change.

    blender -b x.blend --python motion_preview.py -- outdir [max_frames] [action] [framing]

A character (an armature with body animation): side on, a camera that tracks the hips, like the review walk.
A shot (a scene camera and a frame range): through the scene camera. Anything else: prints DOLLY_MOTION_NONE.
action: one of the file's actions to play on the rig instead (a motion test, e.g. "Zen • talk — motion test"; its
" (face)" action, if there is one, plays on the face's shape keys); framing: "track" (default), "full" (the whole body
from the front three-quarters, still: a turn in place) or "close" (waist up, from the front three-quarters: a talk).
Writes outdir/####.png and prints DOLLY_MOTION {"first", "last", "mode"}. Nothing is saved back to the .blend.
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
out = args[0]
max_frames = int(args[1]) if len(args) > 1 else 120
pick = args[2] if len(args) > 2 else ""
framing = (args[3] if len(args) > 3 else "") or "track"
s = bpy.context.scene
s.render.engine = "BLENDER_EEVEE"
s.render.film_transparent = False
s.render.image_settings.file_format = "PNG"
s.render.image_settings.color_mode = "RGB"
s.render.resolution_percentage = 100


def fcurves(a):
    """An action's F-curves: Blender 5 keeps them in layers > strips > channel bags (one per slot)."""
    yield from getattr(a, "fcurves", None) or []
    for layer in getattr(a, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                yield from bag.fcurves


def body_action(a):
    return a is not None and any(fc.data_path.startswith("pose.bones") for fc in fcurves(a))


is_shot = "/scenes/" in bpy.data.filepath.replace("\\", "/")
rig = None
if pick:
    act = bpy.data.actions.get(pick)
    arm = next((o for o in s.objects if o.type == "ARMATURE" and "C Hips 1" in o.data.bones), None) \
        or next((o for o in s.objects if o.type == "ARMATURE"), None)
    if act is None or arm is None:
        print("DOLLY_MOTION_NONE")
        raise SystemExit(0)
    arm.animation_data_create().action = act
    rig, is_shot = arm, False
    face = bpy.data.actions.get(pick + " (face)")
    for o in s.objects:
        if face and o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks:
            o.data.shape_keys.animation_data_create().action = face
if not is_shot and rig is None:
    rig = next((o for o in s.objects if o.type == "ARMATURE" and o.animation_data and body_action(o.animation_data.action)), None)
    if rig is None:                              # the walk kept as an unassigned action (as character_from_base leaves it)
        arm = next((o for o in s.objects if o.type == "ARMATURE"), None)
        act = next((a for a in bpy.data.actions if body_action(a) and not a.name.endswith("motion test")), None)
        if arm and act:
            arm.animation_data_create().action = act
            rig = arm

has_light = any(o.type == "LIGHT" and not o.hide_render for o in s.objects)
if not has_light:
    sun = bpy.data.objects.new("dolly_motion_sun", bpy.data.lights.new("dolly_motion_sun", "SUN"))
    sun.data.energy = 3.0
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    s.collection.objects.link(sun)

if is_shot and s.camera and s.frame_end > s.frame_start:
    mode, first = "camera", s.frame_start
    last = min(s.frame_end, first + max_frames - 1)
    s.render.resolution_x, s.render.resolution_y = 854, 358
elif rig:
    mode = "track"
    act = rig.animation_data.action
    first = int(act.frame_range[0])
    last = min(int(act.frame_range[1]), first + max_frames - 1)
    dg = bpy.context.evaluated_depsgraph_get()
    s.frame_set(first)
    zs = []
    for o in s.objects:
        if o.type == "MESH" and o.visible_get() and not o.hide_render and not any(k in o.name.lower() for k in ("outline", "ground", "preview", "floor")):
            zs += [(o.matrix_world @ Vector(c)).z for c in o.bound_box]
    lo, hi = (min(zs), max(zs)) if zs else (0.0, 2.0)
    height = hi - lo
    cam = bpy.data.objects.new("dolly_motion_cam", bpy.data.cameras.new("dolly_motion_cam"))
    s.collection.objects.link(cam)
    cam.data.lens, cam.data.sensor_fit, cam.data.sensor_height = 40, "VERTICAL", 24
    s.camera = cam
    hips_name = next((n for n in ("C Hips 1", "hips", "Hips", "pelvis") if n in rig.pose.bones), None)
    if framing in ("full", "close"):               # still, from the front three-quarters (the rig faces -Y)
        mode = framing
        cx, cy = rig.matrix_world.translation.x, rig.matrix_world.translation.y
        if framing == "full":
            aim_at, dist = Vector((cx, cy, lo + height * 0.5)), height * 1.75
        else:                                      # waist up, so the hands are in it
            aim_at, dist = Vector((cx, cy, lo + height * 0.7)), height * 1.2
        cam.location = aim_at + Vector((0.55, -1.0, 0.12)).normalized() * dist
        cam.rotation_euler = (aim_at - cam.location).to_track_quat("-Z", "Y").to_euler()
    for f in range(first, last + 1) if mode == "track" else ():
        s.frame_set(f)
        hips = rig.matrix_world @ rig.pose.bones[hips_name].head if hips_name else rig.matrix_world.translation
        cam.location = (hips.x + height * 1.9, hips.y, lo + height * 0.55)
        d = Vector((hips.x, hips.y, lo + height * 0.5)) - cam.location
        cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
    s.render.resolution_x, s.render.resolution_y = 854, 480
else:
    print("DOLLY_MOTION_NONE")
    raise SystemExit(0)

os.makedirs(out, exist_ok=True)
s.frame_start, s.frame_end = first, last
s.render.filepath = os.path.join(out, "####")
bpy.ops.render.render(animation=True)
print("DOLLY_MOTION " + json.dumps({"first": first, "last": last, "mode": mode}))
