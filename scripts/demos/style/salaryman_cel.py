#!/usr/bin/env python3
"""Apply CelLook to the rigged salaryman and render turnaround stills.

The asset arrives as a PBR build with no camera, no lights and no world, so
this also frames it and sets up a background. Roles are bound by *material*
name rather than object name — the meshes are called things like
"BODY • continuous skin mesh" and "Hair lock 07", while the materials are
cleanly named Skin / Hair / Suit / Shirt / Tie / Leather / Sole / Metal / Frame.

Usage (from the project venv, which has bpy):

    .venv313/bin/python scripts/demos/style/salaryman_cel.py
"""

import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "marionette" / "src"))

import bpy
import mathutils

from marionette.looks import CelLook, LookPipeline, zen_preset
from marionette.rigs import render_visible_objects
from marionette.shading import MaterialRole, RoleMap, Selector

BLEND = REPO / "renders/salaryman_rigged/salaryman_rigged.blend"
OUTPUT_DIR = REPO / "renders/salaryman_cel"

RESOLUTION = (1080, 1350)
SAMPLES = 64

#: Light across and slightly above the subject, so the terminator runs down the
#: body instead of flattening it head-on.
PARAMS = zen_preset().model_copy(update={"light_direction": (28.0, 52.0, 0.0)})

#: Metres. The figure is ~1.8 m, so this reads as a couple of pixels at 1080px
#: wide — an ink line, not a border.
OUTLINE_THICKNESS = 0.004

#: Materials ending "| reference color" carry a texture; "| side and back" is
#: the flat back-face variant. Both get the cel treatment.
def _both(stem: str) -> tuple:
    return (f"{stem} | reference color", f"{stem} | side and back")


ROLES = RoleMap(
    {
        MaterialRole.HAIR: Selector(materials=_both("Hair")),
        MaterialRole.SKIN: Selector(materials=_both("Skin")),
        MaterialRole.CLOTH: Selector(
            materials=_both("Suit") + _both("Shirt") + _both("Tie")
        ),
        MaterialRole.PROP: Selector(
            materials=_both("Leather") + _both("Sole") + _both("Metal") + _both("Frame")
        ),
    }
)

#: (name, azimuth in degrees) — 0 faces the character front-on.
VIEWS = [("front", 0.0), ("three_quarter", 35.0), ("profile", 80.0)]


def subject_bounds(scene):
    """World-space bounding box of the meshes that will actually render.

    Render visibility matters here: this rig parks its Rigify control widgets
    in an excluded collection, and the root widget is a flat disc 2.84 m across
    against a 1.73 m figure. Counting it pushes the camera far enough back that
    the character occupies a third of the frame.
    """
    lo = mathutils.Vector((1e9, 1e9, 1e9))
    hi = mathutils.Vector((-1e9, -1e9, -1e9))
    for obj in render_visible_objects(scene):
        if obj.type != "MESH":
            continue
        for corner in obj.bound_box:
            world = obj.matrix_world @ mathutils.Vector(corner)
            lo = mathutils.Vector(map(min, lo, world))
            hi = mathutils.Vector(map(max, hi, world))
    return lo, hi


def add_camera(scene, azimuth_deg: float, margin: float = 1.10):
    """Frame the whole figure from ``azimuth_deg`` around its vertical axis.

    Fits *both* axes. Fitting height alone crops a T-pose, whose arm span is
    wider than the figure is tall in the front view.
    """
    lo, hi = subject_bounds(scene)
    center = (lo + hi) * 0.5
    height = hi.z - lo.z
    # Conservative horizontal extent: the widest the subject can project as it
    # rotates, so one distance works for every azimuth.
    width = max(hi.x - lo.x, hi.y - lo.y)

    camera = bpy.data.objects.get("CelCam")
    if camera is None:
        camera = bpy.data.objects.new("CelCam", bpy.data.cameras.new("CelCam"))
        scene.collection.objects.link(camera)
    camera.data.lens = 85.0  # long lens keeps the face from ballooning

    # With sensor_fit AUTO, sensor_width spans the larger image dimension.
    res_x, res_y = RESOLUTION
    sensor_major = camera.data.sensor_width
    sensor_minor = sensor_major * min(res_x, res_y) / max(res_x, res_y)
    sensor_h, sensor_v = (
        (sensor_major, sensor_minor) if res_x >= res_y else (sensor_minor, sensor_major)
    )

    lens = camera.data.lens
    distance = max(
        height * margin * lens / sensor_v,
        width * margin * lens / sensor_h,
    )

    theta = math.radians(azimuth_deg)
    aim = mathutils.Vector((center.x, center.y, center.z))
    camera.location = (
        aim.x + distance * math.sin(theta),
        aim.y - distance * math.cos(theta),
        aim.z,
    )
    direction = aim - mathutils.Vector(camera.location)
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    scene.camera = camera
    bpy.context.view_layer.update()
    return camera


def add_world(scene, color=(0.88, 0.89, 0.92)):
    """A flat, slightly cool backdrop so the black outline reads cleanly."""
    world = bpy.data.worlds.get("CelWorld") or bpy.data.worlds.new("CelWorld")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    if background is not None:
        background.inputs["Color"].default_value = (*color, 1.0)
        background.inputs["Strength"].default_value = 1.0


def main():
    if not BLEND.exists():
        raise SystemExit(f"blend not found: {BLEND}")

    bpy.ops.wm.open_mainfile(filepath=str(BLEND))
    scene = bpy.context.scene

    look = CelLook(PARAMS, outline_thickness=OUTLINE_THICKNESS, samples=SAMPLES)
    result = LookPipeline(look, roles=ROLES).apply(scene)

    resolved = result.context.resolved
    print("roles bound:")
    for role, names in resolved.items():
        print(f"  {role.value:8} {len(names):3} objects")
    print(f"materials rebuilt: {len(result.context.data.get('materials', []))}")
    print(f"outline hulls:     {result.context.data['outlines']}")
    if result.warnings:
        print("warnings:", result.warnings)

    add_world(scene)
    scene.render.resolution_x, scene.render.resolution_y = RESOLUTION
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    # Keep a little antialiasing here: unlike the test harness, this is meant
    # to be looked at, and a box filter leaves the outline visibly jagged.
    scene.render.filter_size = 1.0

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, azimuth in VIEWS:
        add_camera(scene, azimuth)
        out = OUTPUT_DIR / f"salaryman_cel_{name}.png"
        scene.render.filepath = str(out)
        bpy.ops.render.render(write_still=True)
        print(f"rendered {out}")

    blend_out = OUTPUT_DIR / "salaryman_cel.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_out))
    print(f"saved {blend_out}")


if __name__ == "__main__":
    main()
