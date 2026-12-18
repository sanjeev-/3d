"""Drive cel materials from the scene's actual lights and cast shadows (EEVEE).

The base characters' Arc System Works shader decides light vs shadow from a
direction stored in each material, so lamps have no effect on them. This feeds
it the scene's real lighting instead: a white Diffuse BSDF read through EEVEE's
Shader to RGB, which sums every lamp, colour and cast shadow (plus world light),
then mapped to the -1..1 "dot" the shader's own bands, tints, rims and outlines
already expect. The result stays pure two-tone (or two-shadow-level) cel shading;
only the decision of *where* the light falls comes from the lamps.

Multiple lights add: a surface's band comes from the total light reaching it.
Coloured lights tint the lit tone through the shader's Light Color input.

Shader to RGB exists only in EEVEE; Cycles renders these materials unlit.
The set materials built by the earlier lounge styling already use the same
Diffuse → Shader to RGB approach, so set and characters respond alike.
"""
from __future__ import annotations

GROUP = "Marionette • scene light"
ASW_GROUP = "Arc System Works - Strive"
#: Diffuse light level treated as fully lit; the same default as CelParams.full_light,
#: so characters (this module) and objects (CelLook) switch to lit at the same level.
FULL_LIGHT = .48


def ensure_scene_light_group(full_light: float = FULL_LIGHT):
    """Shared group: outputs Dot (-1..1), Lit (0..1) and Light Color."""
    import bpy

    group = bpy.data.node_groups.get(GROUP)
    if group is not None:
        group.nodes["full light"].outputs[0].default_value = full_light
        return group
    group = bpy.data.node_groups.new(GROUP, "ShaderNodeTree")
    for name, socket in (("Dot", "NodeSocketFloat"), ("Lit", "NodeSocketFloat"), ("Light Color", "NodeSocketColor")):
        group.interface.new_socket(name, in_out="OUTPUT", socket_type=socket)
    n, link = group.nodes, group.links

    def node(kind, name, x, **values):
        item = n.new(kind)
        item.name = item.label = name
        item.location = (x, 0)
        for key, value in values.items():
            setattr(item, key, value)
        return item

    diffuse = node("ShaderNodeBsdfDiffuse", "receiver", -800)
    diffuse.inputs["Color"].default_value = (1, 1, 1, 1)
    to_rgb = node("ShaderNodeShaderToRGB", "actual light and shadows", -600)
    luminance = node("ShaderNodeRGBToBW", "light level", -400)
    full = node("ShaderNodeValue", "full light", -400)
    full.outputs[0].default_value = full_light
    ratio = node("ShaderNodeMath", "lit", -200, operation="DIVIDE", use_clamp=True)
    to_dot = node("ShaderNodeMath", "dot", 0, operation="MULTIPLY_ADD")
    to_dot.inputs[1].default_value = 2.0
    to_dot.inputs[2].default_value = -1.0
    floor = node("ShaderNodeMath", "no light", -200, operation="MAXIMUM")
    floor.inputs[1].default_value = 1e-4
    # Light colour = summed light divided by its brightest channel, so coloured
    # lamps tint the lit tone without brightening it.
    channels = node("ShaderNodeSeparateColor", "channels", -400)
    brightest = node("ShaderNodeMath", "brightest", -200, operation="MAXIMUM")
    brightest_b = node("ShaderNodeMath", "brightest b", -100, operation="MAXIMUM")
    hue = node("ShaderNodeVectorMath", "light colour", 0, operation="DIVIDE")
    out = node("NodeGroupOutput", "output", 200)

    link.new(diffuse.outputs[0], to_rgb.inputs[0])
    link.new(to_rgb.outputs["Color"], luminance.inputs[0])
    link.new(luminance.outputs[0], ratio.inputs[0])
    link.new(full.outputs[0], ratio.inputs[1])
    link.new(ratio.outputs[0], to_dot.inputs[0])
    link.new(to_rgb.outputs["Color"], channels.inputs[0])
    link.new(channels.outputs[0], brightest.inputs[0])
    link.new(channels.outputs[1], brightest.inputs[1])
    link.new(brightest.outputs[0], brightest_b.inputs[0])
    link.new(channels.outputs[2], brightest_b.inputs[1])
    link.new(brightest_b.outputs[0], floor.inputs[0])
    link.new(to_rgb.outputs["Color"], hue.inputs[0])
    link.new(floor.outputs[0], hue.inputs[1])
    link.new(to_dot.outputs[0], out.inputs["Dot"])
    link.new(ratio.outputs[0], out.inputs["Lit"])
    link.new(hue.outputs[0], out.inputs["Light Color"])
    return group


def _instance(tree, group):
    node = next((x for x in tree.nodes if x.type == "GROUP" and x.node_tree == group), None)
    if node is None:
        node = tree.nodes.new("ShaderNodeGroup")
        node.node_tree = group
        node.name = node.label = GROUP
        node.location = (-1400, 400)
    return node


def _is_asw(node) -> bool:
    """The ASW group node, including Blender's ``.001`` copies from appended assets."""
    name = node.node_tree.name if node.type == "GROUP" and node.node_tree else ""
    return name == ASW_GROUP or name.startswith(ASW_GROUP + ".")


def light_asw_material(material, group=None) -> bool:
    """Feed scene lighting into an Arc System Works cel material."""
    tree = material.node_tree if material and material.use_nodes else None
    asw = next((x for x in tree.nodes if _is_asw(x)), None) if tree else None
    if asw is None:
        return False
    source = _instance(tree, group or ensure_scene_light_group())
    # Blended materials render through EEVEE's forward pipeline, whose per-shader
    # texture/sampler budget the extra Shader to RGB pushes past on Metal (the
    # shader fails to compile and renders magenta). Dithered fits and still
    # resolves alpha through TAA.
    if material.surface_render_method == "BLENDED":
        material.surface_render_method = "DITHERED"
    asw.inputs["Light Direction [[Manual // Automatic]]"].default_value = 0.0  # manual: use our dot
    for name, output in (("Light Manaul Dot", "Dot"), ("Light Color", "Light Color")):
        for old in list(asw.inputs[name].links):
            tree.links.remove(old)
        tree.links.new(source.outputs[output], asw.inputs[name])
    return True


def light_emission_material(material, group=None, shadow: float = .35) -> bool:
    """Darken an emission-only drawn material (ink, brows, strands) in shadow."""
    tree = material.node_tree if material and material.use_nodes else None
    if tree is None:
        return False
    emissions = [x for x in tree.nodes if x.type == "EMISSION"]
    if len(emissions) != 1 or any(x.type.startswith("BSDF") or _is_asw(x) for x in tree.nodes):
        return False
    emission = emissions[0]
    if any(x.name == "scene light shade" for x in tree.nodes):
        return True
    source = _instance(tree, group or ensure_scene_light_group())
    level = tree.nodes.new("ShaderNodeMath")
    level.name = "scene light level"
    level.operation = "MULTIPLY_ADD"  # shadow + lit * (1 - shadow)
    level.inputs[1].default_value = 1 - shadow
    level.inputs[2].default_value = shadow
    tree.links.new(source.outputs["Lit"], level.inputs[0])
    shade = tree.nodes.new("ShaderNodeMix")
    shade.name = "scene light shade"
    shade.data_type = "RGBA"
    shade.blend_type = "MULTIPLY"
    shade.inputs["Factor"].default_value = 1.0
    colour = emission.inputs["Color"]
    if colour.is_linked:
        tree.links.new(colour.links[0].from_socket, shade.inputs["A"])
    else:
        shade.inputs["A"].default_value = colour.default_value
    tree.links.new(level.outputs[0], shade.inputs["B"])
    tree.links.new(shade.outputs["Result"], colour)
    return True


def apply_scene_lighting(objects, full_light: float = FULL_LIGHT, shadow: float = .35) -> dict:
    """Make every cel material on ``objects`` respond to scene lights.

    Outline materials (black, unlit by design) and eyes (already BSDF) are left
    alone; linked library materials can't be edited and are reported.
    """
    group = ensure_scene_light_group(full_light)
    report = {"asw": [], "emission": [], "skipped_linked": []}
    seen = set()
    for obj in objects:
        if obj.type != "MESH":
            continue
        for slot in obj.material_slots:
            m = slot.material
            if m is None or m.name in seen or "Outline" in m.name:
                continue
            seen.add(m.name)
            if m.library:
                report["skipped_linked"].append(m.name)
            elif light_asw_material(m, group):
                report["asw"].append(m.name)
            elif light_emission_material(m, group, shadow):
                report["emission"].append(m.name)
    return report


def sharpen_cel_shadows(scene, *, max_resolution: float = .0005) -> list:
    """EEVEE shadow settings that keep cast-shadow edges crisp for cel bands.

    The default soft filtering and coarse shadow maps make the lit/shadow
    threshold land on blurred, mottled edges. Applies to every lamp currently
    in ``scene``; call again after adding lamps. Returns the lamps changed.
    """
    scene.eevee.shadow_resolution_scale = 1.0
    scene.eevee.shadow_ray_count = 1
    scene.eevee.shadow_step_count = 6
    changed = []
    for obj in scene.objects:
        if obj.type == "LIGHT" and not obj.data.library:
            obj.data.shadow_filter_radius = 0.0
            obj.data.shadow_maximum_resolution = max_resolution
            changed.append(obj.name)
    return changed
