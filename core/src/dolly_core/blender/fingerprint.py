# Runs inside Blender (exec'd into a script or the live session). Defines _dolly_fingerprint(): a cheap per-datablock
# signature used to report exactly what an agent's script or on-screen action changed. One definition for both modes.
import hashlib

import bpy


def _dolly_fingerprint():
    def r(v, n=4):
        return tuple(round(x, n) for x in v)

    fp = {}
    for coll in ("objects", "materials", "meshes", "node_groups", "images", "collections", "lights", "worlds"):
        for idb in getattr(bpy.data, coll):
            if getattr(idb, "library", None):
                continue
            parts = [idb.name]
            if coll == "objects":
                parts += [r(idb.location), r(idb.rotation_euler), r(idb.scale), idb.hide_render, idb.hide_viewport,
                          idb.parent.name if idb.parent else None, [sl.material.name if sl.material else None
                                                                    for sl in idb.material_slots],
                          [(m.name, m.type, m.show_render) for m in idb.modifiers]]
            if coll == "meshes":
                parts += [len(idb.vertices), len(idb.polygons), round(sum(v.co.length for v in idb.vertices[:2000]), 3)]
            if coll == "materials":
                parts += [r(idb.diffuse_color, 3), round(idb.roughness, 3), round(idb.metallic, 3)]
            if coll == "images":
                parts += [idb.filepath, bool(idb.packed_file), tuple(idb.size)]
            if coll == "lights":
                parts += [idb.type, round(idb.energy, 3), r(idb.color, 3)]
            if coll == "collections":
                parts += [sorted(o.name for o in idb.objects), idb.hide_render]
            tree = idb if coll == "node_groups" else getattr(idb, "node_tree", None)
            if tree is not None:
                vals = []
                for n in tree.nodes:
                    vals.append(n.name + ":" + n.bl_idname)
                    for i in n.inputs:
                        try:
                            dv = i.default_value
                            vals.append(str(dv[:]) if hasattr(dv, "__len__") else str(dv))
                        except Exception:
                            pass
                vals += [f"{l.from_node.name}.{l.from_socket.name}>{l.to_node.name}.{l.to_socket.name}" for l in tree.links]
                parts.append(hashlib.sha1("|".join(vals).encode()).hexdigest()[:12])
            fp[coll + ":" + idb.name] = str(parts)
    return fp
