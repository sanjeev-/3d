"""Runs inside Blender. Scan a .blend's external file dependencies, or rewrite them and save to a new location.

    blender -b in.blend --python deps.py -- scan   out.json
    blender -b in.blend --python deps.py -- relink out.json mapping.json dst.blend

``mapping.json`` maps absolute old paths to absolute new paths. Every dependency path is written relative to
``dst.blend``. Output is one JSON report per dependency.
"""
import json
import os
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
mode, out = args[0], args[1]

COLLECTIONS = [  # (kind, bpy.data attribute)
    ("library", "libraries"), ("image", "images"), ("sound", "sounds"), ("movieclip", "movieclips"),
    ("font", "fonts"), ("cache_file", "cache_files"), ("volume", "volumes"),
]


def deps():
    for kind, attr in COLLECTIONS:
        for idb in getattr(bpy.data, attr):
            if getattr(idb, "library", None):          # belongs to a linked file; handled when that file is imported
                continue
            fp = getattr(idb, "filepath", "")
            if not fp or (kind == "font" and fp == "<builtin>"):
                continue
            if kind == "image" and idb.source in {"GENERATED", "VIEWER"}:
                continue
            yield kind, idb, fp


records = []
mapping = json.load(open(args[2])) if mode == "relink" else {}
dst = args[3] if mode == "relink" else None
for kind, idb, fp in deps():
    old = os.path.normpath(bpy.path.abspath(fp))
    packed = bool(getattr(idb, "packed_file", None))
    exists = os.path.exists(old)
    rec = {"kind": kind, "name": idb.name, "raw": fp, "abs": old, "exists": exists, "packed": packed,
           "users": idb.users}
    if mode == "relink":
        new = mapping.get(old)
        if new:
            idb.filepath = "//" + os.path.relpath(new, os.path.dirname(dst)).replace(os.sep, "/")
        rec["new"] = new
        rec["written"] = idb.filepath
    records.append(rec)

if mode == "relink":
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=dst, relative_remap=False, compress=True, copy=True)
json.dump(records, open(out, "w"), indent=1)
print("DOLLY_DEPS_OK", mode, len(records))
