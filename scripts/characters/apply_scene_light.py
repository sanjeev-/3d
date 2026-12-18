"""Make a cel character react to the scene's lamps (EEVEE), in place.

    python scripts/characters/apply_scene_light.py CHARACTER.blend [...]

Wires every Arc System Works cel material (and drawn emission strokes) to the
shared ``Marionette • scene light`` group; see marionette.shading.scene_light.
Idempotent. Rebuild order for the base characters: bake_arkit_face.py,
set_teeth_color.py, blend_wrist_seam.py, then this.
"""
import argparse
from pathlib import Path

import bpy

from marionette.shading.scene_light import apply_scene_lighting


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("blends", type=Path, nargs="+")
    for path in parser.parse_args().blends:
        bpy.ops.wm.open_mainfile(filepath=str(path))
        report = apply_scene_lighting(bpy.context.scene.objects)
        bpy.ops.wm.save_mainfile()
        print(path.name, {k: len(v) for k, v in report.items()}, report["skipped_linked"])


if __name__ == "__main__":
    main()
