"""Bake the ARKit-52 face interface onto a zen-rigged character .blend.

Usage (project venv, which has bpy):
    python scripts/characters/bake_arkit_face.py SOURCE.blend OUTPUT.blend

Always bakes from an un-baked source (the base_male_pre_arkit.blend backup
for the base male) so reruns are reproducible. Prints per-shape peak
displacement in eye-distance units; a zero means the recipe did nothing.
"""
import argparse
import json
from pathlib import Path

import bpy

from marionette.face_arkit import ARKIT_52, add_iris_drivers, bake_arkit_shape_keys


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rig", default="zen")
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        parser.error("Bake from an un-baked source into a separate output file")
    bpy.ops.wm.open_mainfile(filepath=str(args.source))
    rig = bpy.data.objects[args.rig]
    report = bake_arkit_shape_keys(rig)
    add_iris_drivers(rig)
    # Gaze keys only drive the iris texture; everything else must move geometry.
    gaze = {n for n in ARKIT_52 if n.startswith(("eyeLookIn", "eyeLookOut"))}
    dead = [n for n, peak in report.items() if peak == 0 and n not in gaze]
    if dead:
        raise SystemExit(f"Recipes with no effect: {dead}")
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output), copy=True)
    print(json.dumps(report, indent=1))
    print(f"Saved {args.output} with {len(report)} ARKit shape keys")


if __name__ == "__main__":
    main()
