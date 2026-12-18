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
    """``collection``: one collection name, or a list (e.g. a base model's rig, body and head collections). Each is
    linked and overridden; references between them (a body's armature modifier, parents) are re-pointed at the
    overrides, so moving the rig moves the whole character."""
    s = bpy.context.scene
    names = [collection] if isinstance(collection, str) else list(collection)
    holder = bpy.data.collections.get(f"CHAR • {name}")
    if holder is None:
        holder = bpy.data.collections.new(f"CHAR • {name}")
        s.collection.children.link(holder)
    with bpy.data.libraries.load(bpy.path.abspath(path), link=True, relative=True) as (src, dst):
        missing = [n for n in names if n not in src.collections]
        if missing:
            raise ValueError(f"{missing} aren't in {path}; it has {list(src.collections)}")
        dst.collections = names
    overrides = []
    for linked in dst.collections:
        holder.children.link(linked)
        ov = linked.override_hierarchy_create(s, bpy.context.view_layer, do_fully_editable=True)
        for parent in [s.collection, *bpy.data.collections]:
            if parent is not holder and ov.name in [c.name for c in parent.children]:
                parent.children.unlink(ov)
        if ov.name not in [c.name for c in holder.children]:
            holder.children.link(ov)
        if linked is not ov and linked.name in [c.name for c in holder.children]:
            holder.children.unlink(linked)
        overrides.append(ov)
    # linked object -> its override, across all of this character's collections
    swap = {}
    for ov in overrides:
        for o in ov.all_objects:
            if o.override_library and o.override_library.reference:
                swap[o.override_library.reference] = o
    for ov in overrides:
        for o in ov.all_objects:
            if o.parent in swap:
                mw = o.matrix_world.copy()
                o.parent = swap[o.parent]
                o.matrix_world = mw
            for m in o.modifiers:
                if getattr(m, "object", None) in swap:
                    m.object = swap[m.object]
            for c in o.constraints:
                if getattr(c, "target", None) in swap:
                    c.target = swap[c.target]
    objs = [o for ov in overrides for o in ov.all_objects]
    # a character file's own working objects (its preview camera, ground, lights) aren't the character: hide them
    # in the shot. (Better: keep them in a top-level `Scene` collection, which is never linked, as sets do.)
    hidden = []
    for o in objs:
        if o.type in ("CAMERA", "LIGHT") or "preview" in o.name.lower():
            o.hide_viewport = o.hide_render = True
            hidden.append(o.name)
    objs = [o for o in objs if o.name not in hidden]
    roots = [o for o in objs if o.parent is None]
    rig = next((o for o in roots if o.type == "ARMATURE"), None) or next((o for o in objs if o.type == "ARMATURE"), None)
    # move the rig and every other root (props, meshes with no parent) by the same amount
    for o in roots:
        o.location = (o.location[0] + location[0], o.location[1] + location[1], o.location[2] + location[2])
        o.rotation_euler[2] += rotation_z
    return {"collection": holder.name, "collections": [o.name for o in overrides], "roots": [o.name for o in roots],
            "rig": rig.name if rig else None, "hidden": hidden}


def _find_layer(lc, coll):
    if lc.collection == coll:
        return lc
    for ch in lc.children:
        r = _find_layer(ch, coll)
        if r:
            return r
    return None
