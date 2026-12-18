"""Runs inside Blender. What a set or character file offers to a shot, as JSON:

    blender -b file.blend --python collections_of.py -- out.json

{"collections": [{"name", "armature": bool, "objects": n, "hidden": bool}], "world": name|null,
 "camera": {"name", "location", "rotation_euler", "lens"}|null  (the file's own preview camera, if any)}
Top-level collections of the file's scene only; the `Scene` collection is listed but marked (it is never linked).
"""
import json
import sys

import bpy

out = sys.argv[sys.argv.index("--") + 1]
s = bpy.context.scene
vl = {c.name: c for c in s.view_layers[0].layer_collection.children}
cols = []
for c in s.collection.children:
    lc = vl.get(c.name)
    cols.append({"name": c.name, "armature": any(o.type == "ARMATURE" for o in c.all_objects),
                 "meshes": sum(o.type == "MESH" for o in c.all_objects), "objects": len(c.all_objects),
                 "hidden": bool(c.hide_render or c.hide_viewport or (lc and (lc.exclude or lc.hide_viewport))),
                 "is_scene_collection": c.name == "Scene"})
cam = s.camera
json.dump({"collections": cols, "world": s.world.name if s.world else None,
           "camera": {"name": cam.name, "location": list(cam.matrix_world.translation),
                      "rotation_euler": list(cam.matrix_world.to_euler()), "lens": cam.data.lens} if cam else None,
           "fps": s.render.fps, "resolution": [s.render.resolution_x, s.render.resolution_y]}, open(out, "w"))
print("DOLLY_COLLECTIONS_OK")
