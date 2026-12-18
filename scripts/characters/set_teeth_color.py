"""Give a zen-rigged character's teeth their own off-white toon material.

The teeth share the skin's ``zen face`` material, whose brown skin tint
leaves them grey-brown. This copies that material (keeping the toon shader) as
``zen teeth`` with a constant base colour and neutral tints, and assigns it to the polygons
skinned to the teeth bones. Idempotent; edits the file in place.

Usage (project venv):
    python scripts/characters/set_teeth_color.py CHARACTER.blend [--color R G B]

Run after bake_arkit_face.py, which rebuilds from the un-baked backup.
"""
import argparse
from pathlib import Path

import bpy

TEETH_BONES = ("C UpperTeeth", "C LowerTeeth")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("blend", type=Path)
    parser.add_argument("--mesh", default="5_face_0.1_16_16")
    parser.add_argument("--source-material", default="zen face")
    # sRGB off-white: mostly white with a slight warm cast.
    parser.add_argument("--color", type=float, nargs=3, default=(.96, .95, .91))
    args = parser.parse_args()

    bpy.ops.wm.open_mainfile(filepath=str(args.blend))
    obj = bpy.data.objects[args.mesh]
    source = bpy.data.materials[args.source_material]
    teeth = bpy.data.materials.get("zen teeth") or source.copy()
    teeth.name = "zen teeth"

    tree = teeth.node_tree
    group = next(n for n in tree.nodes if n.type == "GROUP" and "Base" in n.inputs and n.inputs["Base"].is_linked)
    for link in list(group.inputs["Base"].links):
        tree.links.remove(link)
    rgb = tree.nodes.get("Teeth Colour") or tree.nodes.new("ShaderNodeRGB")
    rgb.name = rgb.label = "Teeth Colour"
    rgb.location = group.location[0] - 300, group.location[1]
    # RGB node values are scene-linear; convert from the sRGB the user thinks in.
    linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in args.color]
    rgb.outputs[0].default_value = (*linear, 1)
    tree.links.new(rgb.outputs[0], group.inputs["Base"])
    # The face material multiplies base and shadows by a brown skin tint; teeth
    # need a neutral base and a light cool-grey shadow instead.
    group.inputs["Base Tint"].default_value = (1, 1, 1, 1)
    for name in ("Shadow 1 Tint", "Shadow 2 Tint"):
        group.inputs[name].default_value = (.85, .85, .9, 1)

    if teeth.name not in obj.data.materials:
        obj.data.materials.append(teeth)
    slot = list(obj.data.materials).index(teeth)
    groups = {obj.vertex_groups[b].index for b in TEETH_BONES if b in obj.vertex_groups}
    count = 0
    for poly in obj.data.polygons:
        if any(g.group in groups and g.weight > .5 for v in poly.vertices for g in obj.data.vertices[v].groups):
            poly.material_index = slot
            count += 1
    if not count:
        raise SystemExit("No teeth polygons found")
    bpy.ops.wm.save_mainfile()
    print(f"Assigned {teeth.name} to {count} teeth polygons in {args.blend}")


if __name__ == "__main__":
    main()
