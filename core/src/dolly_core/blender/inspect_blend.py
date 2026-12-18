"""Runs inside Blender. Describe a .blend for agents and the UI: collections, objects, materials (with every editable
colour), shape keys, lights, cameras, world and render settings.

    blender -b x.blend --python inspect_blend.py -- out.json
"""
import json
import sys

import bpy

out = sys.argv[sys.argv.index("--") + 1]


def hexcolor(rgba):
    # linear -> display sRGB (approximate gamma) so hex values match what people pick in a colour field
    return "#%02x%02x%02x" % tuple(int(round(max(0.0, min(1.0, c)) ** (1 / 2.2) * 255)) for c in rgba[:3])


def color_inputs(node_tree, prefix=""):
    found = []
    if not node_tree:
        return found
    for n in node_tree.nodes:
        for i in n.inputs:
            try:
                if i.type == "RGBA" and not i.is_linked:
                    found.append({"node": prefix + n.name, "input": i.name, "hex": hexcolor(i.default_value)})
            except Exception:
                pass
    return found


def collection_tree(c, depth=0):
    return {"name": c.name, "objects": [o.name for o in c.objects], "hidden_render": c.hide_render,
            "children": [collection_tree(ch, depth + 1) for ch in c.children] if depth < 4 else []}


s = bpy.context.scene
info = {
    "scene": s.name,
    "frame_range": [s.frame_start, s.frame_end],
    "render": {"engine": s.render.engine, "resolution": [s.render.resolution_x, s.render.resolution_y],
               "fps": s.render.fps, "view_transform": s.view_settings.view_transform,
               "look": s.view_settings.look},
    "camera": s.camera.name if s.camera else None,
    "world": None,
    "collections": [collection_tree(c) for c in s.collection.children],
    "objects": [],
    "materials": [],
    "lights": [],
    "cameras": [],
    "libraries": [l.filepath for l in bpy.data.libraries],
}
if s.world:
    info["world"] = {"name": s.world.name, "colors": color_inputs(s.world.node_tree)}

for o in s.objects:
    entry = {"name": o.name, "type": o.type, "linked": bool(o.library),
             "collections": [c.name for c in o.users_collection],
             "dimensions": [round(d, 3) for d in o.dimensions], "location": [round(v, 3) for v in o.location],
             "hidden_render": o.hide_render,
             "materials": [sl.material.name for sl in getattr(o, "material_slots", []) if sl.material]}
    if o.type == "MESH" and o.data.shape_keys:
        entry["shape_keys"] = len(o.data.shape_keys.key_blocks)
    info["objects"].append(entry)
    if o.type == "LIGHT":
        info["lights"].append({"name": o.name, "type": o.data.type, "energy": round(o.data.energy, 2),
                               "color": hexcolor(list(o.data.color) + [1])})
    if o.type == "CAMERA":
        info["cameras"].append({"name": o.name, "lens_mm": round(o.data.lens, 1)})

for m in bpy.data.materials:
    if m.library or m.users == 0:
        continue
    groups = [n.node_tree.name for n in (m.node_tree.nodes if m.node_tree else []) if n.type == "GROUP" and n.node_tree]
    info["materials"].append({"name": m.name, "users": m.users, "node_groups": groups,
                              "colors": color_inputs(m.node_tree),
                              "used_by": sorted({o.name for o in s.objects
                                                 if any(sl.material == m for sl in getattr(o, "material_slots", []))})[:12]})

json.dump(info, open(out, "w"), indent=1)
print("DOLLY_INSPECT_OK", len(info["objects"]), len(info["materials"]))
