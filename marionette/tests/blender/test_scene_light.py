"""marionette.shading.scene_light: characters read the scene's real lamps."""
import pytest

bpy = pytest.importorskip("bpy")

from marionette.looks.params import CelParams  # noqa: E402
from marionette.shading import scene_light  # noqa: E402


@pytest.fixture
def empty():
    bpy.ops.wm.read_homefile(use_empty=True)
    return bpy.context.scene


def _fake_asw_material(name="skin"):
    """A material with a group node exposing the ASW sockets scene_light drives."""
    group = bpy.data.node_groups.get(scene_light.ASW_GROUP) or bpy.data.node_groups.new(
        scene_light.ASW_GROUP, "ShaderNodeTree")
    if not group.interface.items_tree:
        group.interface.new_socket("Light Direction [[Manual // Automatic]]", in_out="INPUT",
                                   socket_type="NodeSocketFloat")
        group.interface.new_socket("Light Manaul Dot", in_out="INPUT", socket_type="NodeSocketFloat")
        group.interface.new_socket("Light Color", in_out="INPUT", socket_type="NodeSocketColor")
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    node = material.node_tree.nodes.new("ShaderNodeGroup")
    node.node_tree = group
    node.inputs["Light Direction [[Manual // Automatic]]"].default_value = 1.0
    material.surface_render_method = "BLENDED"
    return material, node


def test_group_reads_actual_light(empty):
    group = scene_light.ensure_scene_light_group()
    types = {n.bl_idname for n in group.nodes}
    assert {"ShaderNodeBsdfDiffuse", "ShaderNodeShaderToRGB"} <= types
    assert {s.name for s in group.interface.items_tree} == {"Dot", "Lit", "Light Color"}


def test_group_is_shared_and_threshold_matches_cellook(empty):
    first = scene_light.ensure_scene_light_group()
    assert scene_light.ensure_scene_light_group() is first
    assert first.nodes["full light"].outputs[0].default_value == pytest.approx(CelParams().full_light)


def test_asw_material_switches_to_manual_dot_from_scene_light(empty):
    material, asw = _fake_asw_material()
    assert scene_light.light_asw_material(material)
    assert asw.inputs["Light Direction [[Manual // Automatic]]"].default_value == 0.0
    dot = asw.inputs["Light Manaul Dot"].links[0].from_socket
    assert dot.name == "Dot" and dot.node.node_tree.name == scene_light.GROUP
    assert asw.inputs["Light Color"].links[0].from_socket.name == "Light Color"


def test_blended_asw_material_becomes_dithered(empty):
    material, _ = _fake_asw_material()
    scene_light.light_asw_material(material)
    assert material.surface_render_method == "DITHERED"


def test_reapplying_does_not_duplicate_the_group_node(empty):
    material, _ = _fake_asw_material()
    for _ in range(3):
        scene_light.light_asw_material(material)
    groups = [n for n in material.node_tree.nodes if n.type == "GROUP" and n.node_tree.name == scene_light.GROUP]
    assert len(groups) == 1


def test_emission_strokes_darken_in_shadow(empty):
    material = bpy.data.materials.new("ink")
    material.use_nodes = True
    tree = material.node_tree
    for node in list(tree.nodes):
        tree.nodes.remove(node)
    emission = tree.nodes.new("ShaderNodeEmission")
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(emission.outputs[0], out.inputs[0])
    assert scene_light.light_emission_material(material, shadow=.3)
    assert scene_light.light_emission_material(material)  # idempotent
    shade = tree.nodes["scene light shade"]
    assert emission.inputs["Color"].links[0].from_node == shade
    assert tree.nodes["scene light level"].inputs[2].default_value == pytest.approx(.3)


def test_outlines_and_principled_materials_are_left_alone(empty):
    mesh = bpy.data.meshes.new("m")
    obj = bpy.data.objects.new("o", mesh)
    empty.collection.objects.link(obj)
    for name in ("Outline - Strive", "eye"):
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        mesh.materials.append(material)
    report = scene_light.apply_scene_lighting([obj])
    assert report == {"asw": [], "emission": [], "skipped_linked": []}


def test_sharpen_cel_shadows_tightens_every_local_lamp(empty):
    lamp = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "SPOT"))
    empty.collection.objects.link(lamp)
    assert scene_light.sharpen_cel_shadows(empty) == ["Lamp"]
    assert lamp.data.shadow_filter_radius == 0.0
    assert lamp.data.shadow_maximum_resolution == pytest.approx(.0005)
