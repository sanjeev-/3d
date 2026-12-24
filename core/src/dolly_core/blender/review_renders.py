"""Runs inside Blender (EEVEE, the file's own look). Review renders for a base model or a character:

    blender -b model.blend --python review_renders.py -- plan.json outdir

plan: {"turntable_frames": 72, "walk_frames": 120, "talk": {"channels": {arkit: [per-frame values]}, "frames": 72} | null}
Writes outdir/turntable/####.png, outdir/expressions/<name>.png, outdir/walk/####.png, outdir/talk/####.png, the
file's motion tests when it has them (dolly_core.motiontests: outdir/test_turn/####.png, the turn in place full body,
and outdir/test_talk/####.png, the talk waist up with its face, both from the front three-quarters as
motion_preview.py films them) and outdir/report.json (what was rendered, and anything skipped with the reason). Nothing about the look is changed: the
renders use the file's own materials, world and lights, on a copy that is never saved.
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
plan, out = json.load(open(args[0])), args[1]
s = bpy.context.scene
s.render.engine = "BLENDER_EEVEE"
s.render.film_transparent = False
s.render.image_settings.file_format = "PNG"
s.render.image_settings.color_mode = "RGB"
s.render.resolution_percentage = 100
report = {"rendered": [], "skipped": {}}

rig = next((o for o in s.objects if o.type == "ARMATURE" and "C Head 1" in o.data.bones), None) \
    or next((o for o in s.objects if o.type == "ARMATURE"), None)
s.frame_set(1)


def body_meshes():
    out = []
    for o in s.objects:
        n = o.name.lower()
        if o.type == "MESH" and o.visible_get() and not o.hide_render and not any(k in n for k in ("outline", "ground", "preview")):
            out.append(o)
    return out


def bounds():
    dg = bpy.context.evaluated_depsgraph_get()
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in body_meshes():
        e = o.evaluated_get(dg)
        m = e.to_mesh()
        for v in m.vertices:
            w = e.matrix_world @ v.co
            lo = Vector(map(min, lo, w)); hi = Vector(map(max, hi, w))
        e.to_mesh_clear()
    return lo, hi


def new_camera(name, lens=50.0):
    cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    s.collection.objects.link(cam)
    cam.data.lens, cam.data.sensor_fit, cam.data.sensor_height = lens, "VERTICAL", 24
    s.camera = cam
    return cam


def aim(cam, target):
    d = Vector(target) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def render_anim(folder, first, last):
    os.makedirs(os.path.join(out, folder), exist_ok=True)
    s.frame_start, s.frame_end = first, last
    s.render.filepath = os.path.join(out, folder, "####")
    bpy.ops.render.render(animation=True)
    report["rendered"].append(folder)


def render_still(path):
    s.render.filepath = path
    bpy.ops.render.render(write_still=True)


def bone_world(name):
    return rig.matrix_world @ rig.pose.bones[name].head if rig and name in rig.pose.bones else None


def hold_pose_at(frame):
    """Freeze the body at a frame (the rig's own action) so close-ups don't walk away."""
    if not rig or not rig.animation_data or not rig.animation_data.action:
        return
    s.frame_set(frame)
    pose = {pb.name: pb.matrix_basis.copy() for pb in rig.pose.bones}
    rig.animation_data.action = None
    for pb in rig.pose.bones:
        pb.matrix_basis = pose[pb.name]


if rig:                                    # height and framing from the rest pose, not wherever the walk starts
    rig.data.pose_position = "REST"
    bpy.context.view_layer.update()
lo, hi = bounds()
if rig:
    rig.data.pose_position = "POSE"
    bpy.context.view_layer.update()
height = hi.z - lo.z
centre = (lo + hi) / 2
report["height_m"] = round(height, 3)

# --- motion: a walk, from the rig's own animation (the base's walk cycle), side on, tracked ---
walk = rig.animation_data.action if rig and rig.animation_data and rig.animation_data.action else None
if walk is None and rig:
    walk = next((a for a in bpy.data.actions if not a.name.endswith("motion test") and any(fc.data_path.startswith("pose.bones")
                 for fc in getattr(a, "fcurves", []) or [])), None)
    if walk:
        rig.animation_data_create().action = walk
if walk and rig:
    a = int(walk.frame_range[0])
    b = min(int(walk.frame_range[1]), a + int(plan.get("walk_frames", 120)) - 1)
    s.render.resolution_x, s.render.resolution_y = 1280, 720
    cam = new_camera("Dolly review • walk", lens=40)
    for f in range(a, b + 1):
        s.frame_set(f)
        hips = bone_world("C Hips 1") or centre
        cam.location = (hips.x + height * 1.9, hips.y, lo.z + height * 0.55)
        aim(cam, (hips.x, hips.y, lo.z + height * 0.5))
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
    render_anim("walk", a, b)
    report["walk"] = {"action": walk.name, "frames": [a, b]}
else:
    report["skipped"]["walk"] = "no walk or other body animation in this file"

# --- the motion tests next to the walk (a turn in place, a talk), when the file has them: each over its own range,
# still cameras from the front three-quarters (the rig faces -Y), the turn full body, the talk waist up ---
TESTS = {"turn": ("turn in place — motion test", "full"), "talk": ("talk — motion test", "close")}
report["tests"] = {}
face_keys = [o.data.shape_keys for o in s.objects if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks]
for key, (suffix, framing) in TESTS.items() if rig else ():
    act = next((x for x in bpy.data.actions if x.name.endswith(" • " + suffix)), None)
    if act is None:
        continue
    face = bpy.data.actions.get(act.name + " (face)")
    kept = [(k, k.animation_data.action if k.animation_data else None) for k in face_keys]
    rig.animation_data_create().action = act
    for k in face_keys if face else ():
        k.animation_data_create().action = face
    a, b = int(act.frame_range[0]), int(act.frame_range[1])
    s.render.resolution_x, s.render.resolution_y = 1280, 720
    cam = new_camera(f"Dolly review • {key} test", lens=40)
    cx, cy = rig.matrix_world.translation.x, rig.matrix_world.translation.y
    at, dist = ((Vector((cx, cy, lo.z + height * 0.5)), height * 1.75) if framing == "full"
                else (Vector((cx, cy, lo.z + height * 0.7)), height * 1.2))   # waist up, so the hands are in it
    cam.location = at + Vector((0.55, -1.0, 0.12)).normalized() * dist
    aim(cam, at)
    render_anim(f"test_{key}", a, b)
    report["tests"][key] = {"action": act.name, "frames": [a, b], "framing": framing}
    for k, was in kept:
        if k.animation_data:
            k.animation_data.action = was
if rig and report["tests"]:
    rig.animation_data.action = walk                       # back to the walk (or none) for the standing pose below

# --- the turntable in the rig's rest pose (usually a T-pose: the standard for judging proportions), keeping the
# helper bones the face rig depends on (marionette.face_arkit ZEN_KEEP_POSE); then the standing pose (frame 1 of its
# animation) for the expressions and talk, body frozen ---
hold_pose_at(1)
standing = {pb.name: pb.matrix_basis.copy() for pb in rig.pose.bones} if rig else {}
KEEP = set(plan.get("keep_pose", ["Bone"]))
if rig and plan.get("turntable_pose", "rest") == "rest":
    for pb in rig.pose.bones:
        if pb.name not in KEEP:
            pb.matrix_basis.identity()
report["turntable_pose"] = plan.get("turntable_pose", "rest") if rig else "as is"
s.frame_set(1)
lo, hi = bounds()
height, centre = hi.z - lo.z, (lo + hi) / 2
n = int(plan.get("turntable_frames", 72))
s.render.resolution_x, s.render.resolution_y = 720, 960
cam = new_camera("Dolly review • turntable", lens=50)
dist = (height * 1.18 / 2) / math.tan(math.atan(12 / 50))
for k in range(n):
    ang = 2 * math.pi * k / n                               # starts in front (-Y) and orbits to the character's left
    cam.location = (centre.x + dist * math.sin(ang), centre.y - dist * math.cos(ang), centre.z)
    aim(cam, centre)
    cam.keyframe_insert("location", frame=k + 1)
    cam.keyframe_insert("rotation_euler", frame=k + 1)
render_anim("turntable", 1, n)

# --- expressions (ARKit face keys), front close-up, in the standing pose ---
for pb in (rig.pose.bones if rig else []):
    pb.matrix_basis = standing[pb.name]
s.frame_set(1)
faces = [o for o in s.objects if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks]
EXPRESSIONS = {
    "neutral": {},
    "smile": {"mouthSmileLeft": .8, "mouthSmileRight": .8, "cheekSquintLeft": .4, "cheekSquintRight": .4},
    "talk": {"jawOpen": .45, "mouthFunnel": .2},
    "blink": {"eyeBlinkLeft": 1, "eyeBlinkRight": 1},
    "surprise": {"eyeWideLeft": .8, "eyeWideRight": .8, "browInnerUp": .8, "browOuterUpLeft": .6, "browOuterUpRight": .6, "jawOpen": .25},
    "frown": {"mouthFrownLeft": .7, "mouthFrownRight": .7, "browDownLeft": .6, "browDownRight": .6},
}
eyes = [bone_world(b) for b in ("L EyeA 1", "R EyeA 1")]
if faces and all(eyes):
    eye_c = (eyes[0] + eyes[1]) / 2
    eye_d = (eyes[0] - eyes[1]).length
    s.render.resolution_x, s.render.resolution_y = 640, 640
    cam = new_camera("Dolly review • face", lens=50)
    cam.location = (eye_c.x, eye_c.y - eye_d * 8.0, eye_c.z - eye_d * 0.3)    # the head and a little neck
    aim(cam, (eye_c.x, eye_c.y, eye_c.z - eye_d * 0.45))
    for o in faces:
        if o.data.shape_keys.animation_data:
            o.data.shape_keys.animation_data.action = None
    os.makedirs(os.path.join(out, "expressions"), exist_ok=True)
    for name, weights in EXPRESSIONS.items():
        for o in faces:
            for kb in o.data.shape_keys.key_blocks[1:]:
                kb.value = weights.get(kb.name, 0.0)
        render_still(os.path.join(out, "expressions", f"{name}.png"))
    report["rendered"].append("expressions")

    talk = plan.get("talk")
    if talk and talk.get("channels"):
        frames = int(talk["frames"])
        for o in faces:
            key = o.data.shape_keys
            for kb in key.key_blocks[1:]:
                kb.value = 0.0
            for name, vals in talk["channels"].items():
                if name not in key.key_blocks:
                    continue
                kb = key.key_blocks[name]
                for f in range(frames):
                    kb.value = float(vals[f]) if f < len(vals) else 0.0
                    kb.keyframe_insert("value", frame=f + 1)
            for side in ("eyeBlinkLeft", "eyeBlinkRight"):     # one natural blink
                if side in key.key_blocks:
                    kb = key.key_blocks[side]
                    for f, v in ((28, 0), (30, 1), (32, 1), (35, 0)):
                        kb.value = v
                        kb.keyframe_insert("value", frame=f)
        render_anim("talk", 1, frames)
else:
    reason = "no ARKit face shape keys" if not faces else "no eye bones (L EyeA 1 / R EyeA 1) to frame the face"
    report["skipped"]["expressions"] = report["skipped"]["talk"] = reason

json.dump(report, open(os.path.join(out, "report.json"), "w"), indent=1)
print("DOLLY_REVIEW " + json.dumps(report))
