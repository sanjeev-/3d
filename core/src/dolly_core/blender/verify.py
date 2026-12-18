"""Runs inside Blender. Check a .blend opens with every linked library and external file resolved.

    blender -b x.blend --python verify.py -- out.json
"""
import json
import os
import sys

import bpy

out = sys.argv[sys.argv.index("--") + 1]
libs = []
for lib in bpy.data.libraries:
    p = bpy.path.abspath(lib.filepath)
    libs.append({"path": lib.filepath, "exists": os.path.exists(p),
                 "linked_ids": sum(1 for o in bpy.data.objects if o.library == lib)})
missing_files = []
for coll in ("images", "sounds", "movieclips"):
    for idb in getattr(bpy.data, coll):
        if idb.library or not idb.filepath or getattr(idb, "packed_file", None):
            continue
        if coll == "images" and idb.source in {"GENERATED", "VIEWER"}:
            continue
        if not os.path.exists(bpy.path.abspath(idb.filepath)):
            missing_files.append({"kind": coll[:-1], "name": idb.name, "path": idb.filepath, "users": idb.users})
scene = bpy.context.scene
json.dump({"libraries": libs, "missing_files": missing_files, "objects": len(bpy.data.objects),
           "scene": scene.name, "frame_range": [scene.frame_start, scene.frame_end]}, open(out, "w"), indent=1)
print("DOLLY_VERIFY_OK")
