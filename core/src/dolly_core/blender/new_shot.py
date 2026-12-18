"""Runs inside Blender (factory startup, no file). Start a new shot file from a plan, following AGENTS.md:

    blender -b --factory-startup --python new_shot.py -- plan.json out.blend

plan: {"shot": "sc01_sh020", "set": {"name": "lounge", "path": "//../../settings/lounge/lounge.blend",
        "collections": [...top-level, never "Scene"], "world": "World"|null},
       "fps": 24, "frames": 120, "resolution": [1920, 1080],
       "camera": {"location", "rotation_euler", "lens"}|null}
The set's top-level collections are linked (not appended) under one local `SET • <set>` collection and its World
becomes the shot's world; paths stay relative. A starting camera is added, at the set's own preview camera if it has
one: it is the director's to move. Characters are brought in afterwards (shot_tools.link_character).
"""
import json
import math
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
plan, out = json.load(open(args[0])), args[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.name = plan["shot"]
s.render.fps = int(plan.get("fps", 24))
s.frame_start, s.frame_end = 1, max(2, int(plan.get("frames", 120)))
s.render.resolution_x, s.render.resolution_y = plan.get("resolution", [1920, 1080])
s.render.engine = "BLENDER_EEVEE"
bpy.ops.wm.save_as_mainfile(filepath=out, relative_remap=True)       # so relative library paths resolve from here

st = plan["set"]
abs_path = bpy.path.abspath(st["path"])
wanted = [n for n in st["collections"] if n != "Scene"]
with bpy.data.libraries.load(abs_path, link=True, relative=True) as (src, dst):
    missing = [n for n in wanted if n not in src.collections]
    if missing:
        raise SystemExit(f"set is missing collections {missing}")
    dst.collections = wanted
    if st.get("world") and st["world"] in src.worlds:
        dst.worlds = [st["world"]]
holder = bpy.data.collections.new(f"SET • {st['name']}")
s.collection.children.link(holder)
for c in dst.collections:
    holder.children.link(c)
if st.get("world") and dst.worlds:
    s.world = dst.worlds[0]

cam_data = bpy.data.cameras.new(f"{plan['shot'].upper()} Camera")
cam = bpy.data.objects.new(f"{plan['shot'].upper()} Camera", cam_data)
s.collection.objects.link(cam)
c = plan.get("camera")
if c:
    cam.location, cam.rotation_euler, cam_data.lens = c["location"], c["rotation_euler"], c["lens"]
else:
    cam.location, cam.rotation_euler, cam_data.lens = (0, -6, 1.6), (math.radians(88), 0, 0), 35
cam_data.sensor_width = 36
s.camera = cam
bpy.ops.wm.save_mainfile(compress=True, relative_remap=True)
print("DOLLY_NEW_SHOT_OK")
