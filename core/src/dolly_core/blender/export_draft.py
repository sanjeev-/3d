"""Runs inside Blender. Export the scene's Draft GLB for the browser (DOLLY.md section 7.5). The .blend is not saved.

    blender -b scene.blend --python export_draft.py -- out.glb [frame_step]

Prepares the scene so the Draft reads well in three.js:
- every material gets a baked **draft colour** (cel node trees don't survive glTF): the Base Color if it's a plain
  value, else the average of its first image texture, else the viewport colour;
- **inverted-hull outline shells** are tagged (node extras dolly_role="outline"), and the browser draws them as black
  front faces;
- **particle and geometry-nodes emitters** (dust motes...) are left out;
- modifiers are applied (displaced or solidified set pieces otherwise land in the wrong place);
- cameras are not exported: the browser builds them from the Scene sheet, so camera edits need no re-export.
"""
import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
out = args[0]
step = int(args[1]) if len(args) > 1 else 2
t0 = time.time()


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def image_average(img, samples=4096):
    try:
        n = len(img.pixels)
        if not n:
            return None
        px = img.pixels[:]
        stride = max(4, (n // 4 // samples) * 4)
        rs = [px[i] for i in range(0, n, stride)]
        gs = [px[i + 1] for i in range(0, n - 1, stride)]
        bs = [px[i + 2] for i in range(0, n - 2, stride)]
        return [sum(rs) / len(rs), sum(gs) / len(gs), sum(bs) / len(bs)]
    except Exception:
        return None


import re

DIFFUSE_NAME = re.compile(r"(_di\b|_di[._]|diff|base|albedo|_col|color|colour)", re.I)
NOT_DIFFUSE = re.compile(r"(ilm|line|normal|_nrm|_n\b|rough|metal|spec|mask|ao\b|_ac\b|_li\b|shad)", re.I)


def tree_images(nt, depth=0):
    """Image textures in a node tree, including inside node groups."""
    if nt is None or depth > 4:
        return []
    found = []
    for n in nt.nodes:
        if n.type == "TEX_IMAGE" and n.image:
            found.append(n.image)
        elif n.type == "GROUP" and n.node_tree:
            found += tree_images(n.node_tree, depth + 1)
    return found


def draft_colour(mat):
    """A representative flat colour for a material, for the browser Draft (DOLLY.md section 7.5)."""
    nt = mat.node_tree
    if nt:
        for n in nt.nodes:                                   # 1. plain PBR base colour
            if n.type == "BSDF_PRINCIPLED":
                bc = n.inputs.get("Base Color")
                if bc is not None and not bc.is_linked:
                    return list(bc.default_value[:3])
        for n in nt.nodes:                                   # 2. toon ramp: its lit tone
            if n.type == "VALTORGB":
                return list(n.color_ramp.evaluate(0.7)[:3])
        for n in nt.nodes:                                   # 3. emission colour
            if n.type == "EMISSION":
                c = n.inputs.get("Color")
                if c is not None and not c.is_linked:
                    return list(c.default_value[:3])
        imgs = tree_images(nt)                               # 4. the most diffuse-looking texture
        imgs.sort(key=lambda im: (0 if DIFFUSE_NAME.search(im.name) else 1, 1 if NOT_DIFFUSE.search(im.name) else 0))
        for im in imgs:
            if NOT_DIFFUSE.search(im.name) and not DIFFUSE_NAME.search(im.name):
                continue
            avg = image_average(im)
            if avg:
                # byte images report pixels in their own colour space; glTF base colour is linear
                return [srgb_to_linear(c) for c in avg] if im.colorspace_settings.name == "sRGB" else avg
    return list(mat.diffuse_color[:3])                       # 5. viewport colour


def is_outline(obj):
    name = obj.name.lower()
    if "outline" in name or name.endswith(" out") or name.endswith("_out") or " out." in name:
        return True
    mats = [sl.material for sl in obj.material_slots if sl.material]
    return bool(mats) and all(m.use_backface_culling and max(m.diffuse_color[:3]) < 0.05 for m in mats)


def is_emitter(obj):
    if obj.type != "MESH":
        return False
    if any(m.type == "PARTICLE_SYSTEM" for m in obj.modifiers):
        return True
    name = obj.name.lower()
    return "dust" in name or "particle" in name or "emitter" in name


# 1. bake draft colours: replace each material's tree with a plain Principled BSDF of that colour (export copy only).
#    Linked materials (from the set or character files) are read-only, so make them local in this throwaway copy first.
if any(m.library for m in bpy.data.materials):
    bpy.ops.object.make_local(type="ALL")          # objects + their data, so linked materials become editable here
baked = 0
for mat in bpy.data.materials:
    if mat.library or not mat.use_nodes:
        continue
    col = draft_colour(mat)
    nt = mat.node_tree
    nt.nodes.clear()
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (*col, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.8
    outn = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(bsdf.outputs[0], outn.inputs[0])
    baked += 1

# 2. tags and exclusions
for obj in bpy.context.scene.objects:
    if is_emitter(obj):
        obj.hide_render = True
        obj.hide_set(True)
    elif obj.type == "MESH" and is_outline(obj):
        obj["dolly_role"] = "outline"

# 3. export
s = bpy.context.scene
bpy.ops.export_scene.gltf(
    filepath=out, export_format="GLB", export_cameras=False, export_lights=False, export_extras=True,
    export_animations=True, export_animation_mode="SCENE", export_force_sampling=True, export_frame_step=step,
    export_frame_range=True, export_morph=True, export_morph_animation=True, export_skins=True, export_apply=True,
    export_draco_mesh_compression_enable=True, export_image_format="NONE", use_visible=True, use_renderable=True,
)
import os
print("DOLLY_DRAFT_OK", baked, round(time.time() - t0, 1), round(os.path.getsize(out) / 1e6, 2))
