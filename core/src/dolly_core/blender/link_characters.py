"""Runs inside Blender on a new shot file. Link each character (with an override, under `CHAR • <name>`) and stand
them side by side about 3.5 m in front of the shot camera, facing it: a starting point the agent and the director
then move.

    blender -b shot.blend --python link_characters.py -- characters.json
characters.json: [{"name": "Viktor", "path": "//../../characters/viktor/viktor.blend", "collection": "Viktor_v2"}]
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_tools  # noqa: E402

chars = json.load(open(sys.argv[sys.argv.index("--") + 1]))
cam = bpy.context.scene.camera
fwd = cam.matrix_world.to_quaternion() @ Vector((0, 0, -1))
flat = Vector((fwd.x, fwd.y, 0)).normalized() if Vector((fwd.x, fwd.y)).length > 1e-3 else Vector((0, 1, 0))
side = Vector((flat.y, -flat.x, 0))
centre = cam.matrix_world.translation + flat * 3.5
centre.z = 0.0
face = math.atan2(-flat.x, flat.y) + math.pi           # face back towards the camera
out = []
for i, c in enumerate(chars):
    offset = (i - (len(chars) - 1) / 2) * 0.9
    p = centre + side * offset
    out.append(dict(shot_tools.link_character(c["path"], c["collection"], c["name"], location=(p.x, p.y, 0.0),
                                              rotation_z=face), name=c["name"]))
bpy.ops.wm.save_mainfile(compress=True, relative_remap=True)
print("DOLLY_LINKED " + json.dumps(out))
