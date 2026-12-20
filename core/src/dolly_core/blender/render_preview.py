"""Runs inside Blender. Render a quick preview of whatever the file shows, from a temporary camera that frames the
visible geometry, so it works on any character or set file without relying on the file's own cameras.

    blender -b x.blend --python render_preview.py -- out.png [view] [engine] [width] [height]

view: front | three_quarter | side | back | face (a head close-up) | camera (use the scene camera). engine: EEVEE (look) | WORKBENCH (fast, any GPU).
Optional [frame] [camera_name] render that frame through that camera (the Scene workspace's Look view).
Nothing is saved back to the .blend.
"""
import math
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
out = args[0]
view = args[1] if len(args) > 1 else "three_quarter"
engine = (args[2] if len(args) > 2 else "EEVEE").upper()
width, height = (int(args[3]), int(args[4])) if len(args) > 4 else (640, 800)
frame = int(args[5]) if len(args) > 5 and args[5] not in ("", "-") else None
camera_name = args[6] if len(args) > 6 and args[6] not in ("", "-") else None
s = bpy.context.scene
if frame is not None:
    s.frame_set(frame)
if camera_name:
    cam_obj = bpy.data.objects.get(camera_name)
    if cam_obj is None or cam_obj.type != "CAMERA":
        raise SystemExit(f"no camera called {camera_name!r}")
    s.camera = cam_obj


def visible_meshes():
    for o in s.objects:
        if o.type in {"MESH", "CURVE", "SURFACE", "META", "FONT"} and not o.hide_render and o.visible_get():
            yield o


def frame_objects():
    """Visible geometry minus floors and backdrops: flat planes much larger than everything else."""
    objs = list(visible_meshes())
    if len(objs) < 2:
        return objs
    sizes = sorted(max(o.dimensions) for o in objs)
    median = sizes[len(sizes) // 2] or 1.0
    return [o for o in objs if not (max(o.dimensions) > 4 * median and min(o.dimensions) < 0.02 * max(o.dimensions))]


pts = [o.matrix_world @ Vector(c) for o in frame_objects() for c in o.bound_box]
if view != "camera" or not s.camera:
    if not pts:
        raise SystemExit("nothing visible to frame")
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center, size = (lo + hi) / 2, hi - lo
    cam_data = bpy.data.cameras.new("dolly_preview_cam")
    cam_data.lens = 50
    cam = bpy.data.objects.new("dolly_preview_cam", cam_data)
    s.collection.objects.link(cam)
    # characters face -Y in this project (Blender front view); sets get a raised three-quarter view
    rig = next((o for o in s.objects if o.type == "ARMATURE" and "L EyeA 1" in o.pose.bones and "R EyeA 1" in o.pose.bones), None)
    if view == "face" and rig:
        # a close-up of the head, framed from the eye bones (the zen face rig)
        l, r = (rig.matrix_world @ rig.pose.bones[n].head for n in ("L EyeA 1", "R EyeA 1"))
        eye_c, eye_d = (l + r) / 2, (l - r).length
        cam.location = eye_c + Vector((0, -eye_d * 8.0, -eye_d * 0.3))
        direction = Vector((eye_c.x, eye_c.y, eye_c.z - eye_d * 0.45)) - cam.location
    else:
        if view == "face":                                   # no face rig: the top of the figure
            center = Vector((center.x, center.y, hi.z - size.z * 0.1)); size = Vector((size.x, size.y, size.z * 0.2))
        angle = {"front": 0.0, "face": 0.0, "three_quarter": math.radians(35), "side": math.radians(90),
                 "back": math.radians(180)}.get(view, math.radians(35))
        radius = max(size.x, size.y, size.z) * 1.9 + 0.5
        lift = size.z * (0.05 if size.z > max(size.x, size.y) else 0.45)
        cam.location = center + Vector((radius * math.sin(angle), -radius * math.cos(angle), lift))
        direction = center - cam.location
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    s.camera = cam
    has_light = any(o.type == "LIGHT" and not o.hide_render for o in s.objects)
    if not has_light:
        sun_data = bpy.data.lights.new("dolly_preview_sun", "SUN")
        sun_data.energy = 3.0
        sun = bpy.data.objects.new("dolly_preview_sun", sun_data)
        sun.rotation_euler = (math.radians(50), 0, math.radians(30))
        s.collection.objects.link(sun)

s.render.engine = "BLENDER_EEVEE" if engine == "EEVEE" else "BLENDER_WORKBENCH"
if engine == "WORKBENCH":
    s.display.shading.light = "STUDIO"
    s.display.shading.color_type = "MATERIAL"
s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = width, height, 100
s.render.film_transparent = False
s.render.image_settings.file_format = "PNG"
s.render.filepath = out
bpy.ops.render.render(write_still=True)
print("DOLLY_PREVIEW_OK", out)
