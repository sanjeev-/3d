"""Runs inside Blender on a shot file. A camera set-up from the script's shot marks (dolly_core.camera), in two steps:

    blender -b shot.blend --python shot_camera.py -- measure out.json [frame]
    blender -b shot.blend --python shot_camera.py -- place plan.json
    blender -b shot.blend --python shot_camera.py -- sightlines out.json measure.json subjects.json [frame]

measure (reads only): each character in the shot (top-level "CHAR • <name>" collections, or ones linked from a
characters/ library, as the Scene sheet finds them) at ``frame`` (default: the scene's first frame): feet and
head-top heights and centre from its visible meshes, its standing height (the same meshes in the rig's rest pose), its eyes (the rig's eye bones, else just under the head top),
which way it faces (the rig's -Y), and its shoulders; plus the shot camera (location, lens, sensor, whether it moves
or is linked) and the render size. Writes out.json and prints DOLLY_CAMERA_MEASURE {characters, camera}.

place: puts the shot camera where the plan says (location, rotation, lens, sensor), or adds one ("Camera") when the
shot has none, and saves. Refuses a camera that moves (keys), is driven or constrained, or is linked from a library,
since a still set-up can't be laid over those. Prints DOLLY_CAMERA {camera, created, before}.

sightlines (reads only, after place): from the shot camera to each subject's eyes and head top, and its chest, hips
and knees when they're in frame, what's in the way (the first rendered object a ray meets that isn't the subject's
own): {subject: [{"part", "blocker", "collection"}]}. Report only: the camera is never moved to avoid it. Writes
out.json and prints DOLLY_CAMERA_SIGHTLINES {subject: [parts blocked]}.
"""
import json
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
mode = args[0]
s = bpy.context.scene


def fcurves(action):
    if action is None:
        return []
    found = list(getattr(action, "fcurves", []) or [])
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                found.extend(bag.fcurves)
    return found


def moves(o):
    ad = o.animation_data
    keyed = bool(ad and (fcurves(ad.action) or ad.nla_tracks)) or bool(o.data.animation_data and fcurves(o.data.animation_data.action))
    return keyed or bool(ad and ad.drivers) or any(not c.mute for c in o.constraints) or o.parent is not None


def characters():
    for c in s.collection.children:
        lib = c.library.filepath if c.library else ""
        if c.name.upper().startswith("CHAR") or "/characters/" in lib.replace("\\", "/"):
            yield c


def r(v, n=4):
    return [round(float(x), n) for x in v]


def bounds(meshes):
    dg = bpy.context.evaluated_depsgraph_get()
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in meshes:
        e = o.evaluated_get(dg)
        m = e.to_mesh()
        for v in m.vertices:
            w = e.matrix_world @ v.co
            lo, hi = Vector(map(min, lo, w)), Vector(map(max, hi, w))
        e.to_mesh_clear()
    return lo, hi


def stature(rig, meshes):
    """Standing height: the meshes' height with the rig in its rest pose (the base models stand at rest)."""
    if rig is None or rig.library is not None and rig.override_library is None:
        return None
    keep = rig.data.pose_position
    try:
        rig.data.pose_position = "REST"
        bpy.context.view_layer.update()
        lo, hi = bounds(meshes)
    except (AttributeError, RuntimeError):                  # a linked armature's data can't be changed
        return None
    finally:
        try:
            rig.data.pose_position = keep
            bpy.context.view_layer.update()
        except (AttributeError, RuntimeError):
            pass
    return round(hi.z - lo.z, 4) if hi.z > lo.z else None


def measure(out, frame):
    s.frame_set(frame or s.frame_start)
    chars = []
    for coll in characters():
        objs = list(coll.all_objects)
        meshes = [o for o in objs if o.type == "MESH" and not o.hide_render and o.visible_get()
                  and not any(k in o.name.lower() for k in ("outline", " out", "shadow", "ground"))]
        rig = next((o for o in objs if o.type == "ARMATURE"), None)
        tall = stature(rig, meshes)
        lo, hi = bounds(meshes)
        if hi.z < lo.z:
            continue
        bone = lambda n: rig.matrix_world @ rig.pose.bones[n].head if rig and n in rig.pose.bones else None
        h = hi.z - lo.z
        centre = (lo + hi) / 2
        eyes = [bone(n) for n in ("L EyeA 1", "R EyeA 1")]
        eye = (eyes[0] + eyes[1]) / 2 if all(eyes) else Vector((centre.x, centre.y, hi.z - 0.07 * h))
        facing = (rig.matrix_world.to_3x3() @ Vector((0, -1, 0))) if rig else Vector((0, -1, 0))
        facing.z = 0
        facing = facing.normalized() if facing.length > 1e-6 else Vector((0, -1, 0))
        shoulders = [b for b in (bone("L UpperArm 1"), bone("R UpperArm 1")) if b is not None]
        hips = bone("C Hips 1")
        c_xy = (hips.x, hips.y) if hips is not None else (centre.x, centre.y)    # the body, not a stretched-out arm
        name = coll.name.split("•")[-1].strip() if "•" in coll.name else coll.name.replace("CHAR", "").strip(" _-")
        chars.append({"name": name or coll.name, "collection": coll.name, "feet": round(lo.z, 4), "head_top": round(hi.z, 4),
                      "stature": tall,
                      "centre": r(c_xy), "eyes": r(eye), "facing": r(facing[:2]), "shoulders": [r(b) for b in shoulders]})
    cam = s.camera
    camera = None
    if cam is not None:
        camera = {"name": cam.name, "location": r(cam.matrix_world.translation), "rotation_euler": r(cam.rotation_euler, 5),
                  "lens": round(cam.data.lens, 3), "sensor_width": round(cam.data.sensor_width, 3), "sensor_fit": cam.data.sensor_fit,
                  "moves": moves(cam), "linked": cam.library is not None}
    res = {"characters": chars, "camera": camera, "frame": s.frame_current,
           "resolution": [s.render.resolution_x, s.render.resolution_y]}
    json.dump(res, open(out, "w"), indent=1)
    print("DOLLY_CAMERA_MEASURE " + json.dumps({"characters": [c["name"] for c in chars], "camera": camera and camera["name"]}))


def place(plan_path):
    plan = json.load(open(plan_path))
    cam = s.camera
    created = False
    before = None
    if cam is not None:
        if cam.library is not None or cam.override_library is not None:
            raise SystemExit(f"The shot camera {cam.name} is linked from a library; set it up in Blender.")
        if moves(cam):
            raise SystemExit(f"The shot camera {cam.name} moves (keys, drivers, constraints or a parent); "
                             "Dolly only proposes a still set-up. Set this one up in Blender.")
        before = {"location": r(cam.location), "rotation_euler": r(cam.rotation_euler, 5), "lens": round(cam.data.lens, 3)}
    else:
        cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        s.collection.objects.link(cam)
        s.camera = cam
        created = True
    cam.rotation_mode = "XYZ"
    cam.location = plan["location"]
    cam.rotation_euler = plan["rotation_euler"]
    cam.data.lens = plan["lens"]
    cam.data.sensor_width = plan.get("sensor_width", 36.0)
    cam.data.sensor_fit = plan.get("sensor_fit", "HORIZONTAL")
    bpy.ops.wm.save_mainfile(compress=True)
    print("DOLLY_CAMERA " + json.dumps({"camera": cam.name, "created": created, "before": before}))


def sightlines(out, measure_path, subjects_path, frame=0):
    from bpy_extras.object_utils import world_to_camera_view
    m = json.load(open(measure_path))
    want = set(json.load(open(subjects_path)))
    if frame:
        s.frame_set(frame)
    cam = s.camera
    dg = bpy.context.evaluated_depsgraph_get()
    origin = cam.matrix_world.translation.copy()
    owner = {}                                            # object -> the top-level collection it's in (a set, a CHAR)
    for top in s.collection.children:
        for o in top.all_objects:
            owner.setdefault(o.name, top.name)
    res = {}
    for ch in m["characters"]:
        if want and ch["name"] not in want:
            continue
        coll = bpy.data.collections.get(ch["collection"])
        own = {o.name for o in coll.all_objects} if coll else set()
        h = ch["head_top"] - ch["feet"]
        ex, ey, ez = ch["eyes"]
        cx, cy = ch["centre"]
        rig = next((o for o in coll.all_objects if o.type == "ARMATURE"), None) if coll else None
        bone = lambda n: tuple(rig.matrix_world @ rig.pose.bones[n].head) if rig and n in rig.pose.bones else None
        # the body from the rig where it has the base bones (a seated character's hips aren't at standing height)
        body = [("chest", bone("C Spine 3") or (cx, cy, ch["feet"] + 0.72 * h)),
                ("hips", bone("C Hips 1") or (cx, cy, ch["feet"] + 0.52 * h)),
                ("knees", bone("L Calf 1") or (cx, cy, ch["feet"] + 0.27 * h))] + ([("knees", bone("R Calf 1"))] if bone("R Calf 1") else [])
        parts = [("eyes", (ex, ey, ez)), ("head", (ex, ey, ch["head_top"] - 0.04 * h))] + body
        found = []
        for part, p in parts:
            p = Vector(p)
            v = world_to_camera_view(s, cam, p)
            if not (0 <= v.x <= 1 and 0 <= v.y <= 1 and v.z > 0):
                continue                                  # out of frame: nothing to block
            start, left = origin.copy(), (p - origin).length - 0.03
            d = (p - origin).normalized()
            for _ in range(8):                            # step past what doesn't render (helpers, the subject's outline)
                hit, loc, _n, _i, obj, _m = s.ray_cast(dg, start, d, distance=left)
                if not hit:
                    break
                base = obj.original if hasattr(obj, "original") else obj
                if base.hide_render or base.name in own or base.display_type in ("WIRE", "BOUNDS"):
                    moved = (loc - start).length + 0.002
                    start, left = loc + d * 0.002, left - moved
                    if left <= 0:
                        break
                    continue
                found.append({"part": part, "blocker": base.name, "collection": owner.get(base.name, "")})
                break
        res[ch["name"]] = found
    json.dump(res, open(out, "w"), indent=1)
    print("DOLLY_CAMERA_SIGHTLINES " + json.dumps({k: [f["part"] for f in v] for k, v in res.items()}))


if mode == "measure":
    measure(args[1], int(args[2]) if len(args) > 2 else 0)
elif mode == "place":
    place(args[1])
elif mode == "sightlines":
    sightlines(args[1], args[2], args[3], int(args[4]) if len(args) > 4 else 0)
else:
    raise SystemExit(f"unknown mode {mode!r}")
