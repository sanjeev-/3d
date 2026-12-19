"""Runs inside Blender. Mix a shot's sound strips down to one WAV for its frame range.

    blender -b shot.blend --python mixdown.py -- out.wav first last
Prints DOLLY_MIXDOWN none if the shot has no sound.
"""
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
out, first, last = args[0], int(args[1]), int(args[2])
s = bpy.context.scene
ed = s.sequence_editor
sounds = [st for st in (ed.strips_all if ed else []) if st.type == "SOUND" and not st.mute]
if not sounds:
    print("DOLLY_MIXDOWN none")
else:
    s.frame_start, s.frame_end = first, last
    bpy.ops.sound.mixdown(filepath=out, check_existing=False, relative_path=False, container="WAV", codec="PCM",
                          format="S16", mixrate=48000, channels="STEREO")
    print("DOLLY_MIXDOWN ok", len(sounds))
