"""Runs inside Blender. Render a shot's frames with EEVEE (never Cycles) through its camera.

    blender -b shot.blend --python render_frames.py -- outdir first last quality [step]

quality: "preview" (half resolution, 16 samples: for checking motion and framing) or "final" (the file's own
resolution and samples). step 2 renders every other frame (first, first + 2, ...), for animating on twos: the shot
job holds each one for two frames. Frames are written as outdir/frame_0001.png ... Prints DOLLY_GPU <renderer>.
"""
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
out, first, last, quality = args[0], int(args[1]), int(args[2]), args[3]
step = int(args[4]) if len(args) > 4 else 1
s = bpy.context.scene
s.render.engine = "BLENDER_EEVEE"
if quality == "preview":
    s.render.resolution_percentage = 50
    s.eevee.taa_render_samples = 16
else:
    s.render.resolution_percentage = 100
s.render.image_settings.file_format = "PNG"
s.render.image_settings.color_mode = "RGB"
s.render.image_settings.color_depth = "8"
s.render.film_transparent = False
s.render.use_file_extension = True
s.render.filepath = out.rstrip("/") + "/frame_####"
s.frame_start, s.frame_end, s.frame_step = first, last, max(1, step)
try:
    import gpu
    print("DOLLY_GPU", gpu.platform.renderer_get(), flush=True)
except Exception as e:                                   # noqa: BLE001
    print("DOLLY_GPU unknown", e, flush=True)
bpy.ops.render.render(animation=True)
print("DOLLY_FRAMES_OK", first, last)
