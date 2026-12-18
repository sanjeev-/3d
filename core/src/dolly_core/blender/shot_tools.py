"""Helpers for building shot files, importable from run_bpy scripts (`import shot_tools`).

    shot_tools.character_collections("//../../characters/viktor/viktor.blend")
    shot_tools.link_character("//../../characters/viktor/viktor.blend", "Viktor_v2", "Viktor",
                              location=(1.8, -0.3, 0), rotation_z=1.57)

A character is linked (so changes to the character file reach every shot) and given a library override so it can be
posed and moved in this shot, nested under a local `CHAR • <name>` collection.
"""
import bpy


def character_collections(path):
    """Collection names in a character file (to choose which one is the character)."""
    with bpy.data.libraries.load(bpy.path.abspath(path), link=True, relative=True) as (src, _):
        return list(src.collections)


def link_character(path, collection, name, location=(0.0, 0.0, 0.0), rotation_z=0.0):
    s = bpy.context.scene
    holder = bpy.data.collections.get(f"CHAR • {name}")
    if holder is None:
        holder = bpy.data.collections.new(f"CHAR • {name}")
        s.collection.children.link(holder)
    with bpy.data.libraries.load(bpy.path.abspath(path), link=True, relative=True) as (src, dst):
        if collection not in src.collections:
            raise ValueError(f"{collection!r} isn't in {path}; it has {list(src.collections)}")
        dst.collections = [collection]
    linked = dst.collections[0]
    holder.children.link(linked)
    layer = _find_layer(bpy.context.view_layer.layer_collection, linked)
    override = linked.override_hierarchy_create(s, bpy.context.view_layer, do_fully_editable=True)
    if override.name not in [c.name for c in holder.children]:
        for parent in [s.collection, *bpy.data.collections]:
            if override.name in [c.name for c in parent.children] and parent is not holder:
                parent.children.unlink(override)
        if override.name not in [c.name for c in holder.children]:
            holder.children.link(override)
    if linked.name in [c.name for c in holder.children] and linked is not override:
        holder.children.unlink(linked)
    roots = [o for o in override.all_objects if o.parent is None]
    for o in roots:
        o.location = (o.location[0] + location[0], o.location[1] + location[1], o.location[2] + location[2])
        o.rotation_euler[2] += rotation_z
    del layer
    return {"collection": override.name, "roots": [o.name for o in roots],
            "rig": next((o.name for o in override.all_objects if o.type == "ARMATURE"), None)}


def _find_layer(lc, coll):
    if lc.collection == coll:
        return lc
    for ch in lc.children:
        r = _find_layer(ch, coll)
        if r:
            return r
    return None
