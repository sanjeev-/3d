#!/usr/bin/env python3
"""
slice_sheet.py - cut a 2x6 contact sheet (2.39:1) back into numbered panels.

Usage:
    python3 slice_sheet.py SHEET.png --scene 12 --start 10 --step 10
    python3 slice_sheet.py SHEET.png --out panels/ --width 3840
    python3 slice_sheet.py *.png --scene 12          # several sheets at once

Options:
    --scene N     scene number used in filenames (default 1)
    --start N     first shot number (default 10)
    --step  N     increment between shots (default 10, so SH010, SH020...)
    --width N     resize each panel to this width, keeping 2.39:1 (default: native)
    --out DIR     output folder (default ./panels)
    --skip-blank  don't export panels that are essentially empty

Filenames come out as SC012_SH010.png, SC012_SH020.png, ... which sorts
correctly and matches a Blender / editor shot-numbering scheme.

Requires Pillow:  pip install pillow
"""

import argparse
import os
import sys
import glob

try:
    from PIL import Image
except ImportError:
    sys.exit("Pillow is not installed. Run: pip install pillow")

# --- geometry of the template this script is paired with ---
TEMPLATE_W = 3360
TEMPLATE_H = 5208
COLS, ROWS = 2, 6
PANEL_W = 1500
PANEL_H = 628
MARGIN_X = 120
GUTTER_X = 120
TOP = 240
CAPTION_H = 110
ROW_GAP = 80
ROW_BLOCK = PANEL_H + CAPTION_H + ROW_GAP


def panel_box(index, scale):
    """Pixel box of panel `index` (0-based, reading order) at a given scale."""
    r, c = divmod(index, COLS)
    x = MARGIN_X + c * (PANEL_W + GUTTER_X)
    y = TOP + r * ROW_BLOCK
    # inset by the 4px border so the drawn frame line isn't baked into the panel
    inset = 10
    box = (x + inset, y + inset, x + PANEL_W - inset, y + PANEL_H - inset)
    return tuple(round(v * scale) for v in box)


def is_blank(img, ink=150, ratio=0.0015):
    """True if the panel holds no real drawing.

    The printed guides (thirds, centre cross) are light grey, so only pixels
    darker than `ink` count as drawing.
    """
    grey = img.convert("L")
    hist = grey.histogram()
    dark = sum(hist[:ink])
    return dark / (grey.width * grey.height) < ratio


def slice_sheet(path, args, counter):
    img = Image.open(path).convert("RGB")
    scale = img.width / TEMPLATE_W
    expected_h = round(TEMPLATE_H * scale)
    if abs(img.height - expected_h) > 4:
        print(f"  ! {os.path.basename(path)}: size {img.width}x{img.height} "
              f"doesn't match the template ratio (expected ~{img.width}x{expected_h}). "
              f"Slicing anyway - check the results.")

    made = []
    for i in range(COLS * ROWS):
        panel = img.crop(panel_box(i, scale))
        if args.skip_blank and is_blank(panel):
            continue
        if args.width:
            h = round(args.width / 2.39)
            if h % 2:
                h += 1  # even height keeps video encoders happy
            panel = panel.resize((args.width, h), Image.LANCZOS)
        shot = args.start + counter[0] * args.step
        name = f"SC{args.scene:03d}_SH{shot:03d}.png"
        panel.save(os.path.join(args.out, name))
        made.append(name)
        counter[0] += 1
    return made


def main():
    p = argparse.ArgumentParser(description="Slice a 2x6 storyboard contact sheet into panels.")
    p.add_argument("sheets", nargs="+", help="exported sheet PNG(s), in order")
    p.add_argument("--scene", type=int, default=1)
    p.add_argument("--start", type=int, default=10)
    p.add_argument("--step", type=int, default=10)
    p.add_argument("--width", type=int, default=None)
    p.add_argument("--out", default="panels")
    p.add_argument("--skip-blank", action="store_true")
    args = p.parse_args()

    files = []
    for pattern in args.sheets:
        files.extend(sorted(glob.glob(pattern)) or [pattern])

    os.makedirs(args.out, exist_ok=True)
    counter = [0]
    total = 0
    for f in files:
        if not os.path.exists(f):
            print(f"  ! missing: {f}")
            continue
        made = slice_sheet(f, args, counter)
        total += len(made)
        print(f"{os.path.basename(f)} -> {len(made)} panels")

    print(f"\n{total} panels written to {os.path.abspath(args.out)}/")


if __name__ == "__main__":
    main()
