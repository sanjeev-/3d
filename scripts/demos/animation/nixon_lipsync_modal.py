#!/usr/bin/env python3
"""
Talking-head lip-sync render for the simple_animation face reading Nixon's
Checkers-speech opener, using Modal cloud GPUs.

Pipeline:
    1. Whisper (word timestamps)  → planned viseme timeline
    2. Preston-Blair viseme       → 3-shape mouth (Open/Triangle/Closed)
    3. Per-frame Modal task swaps mouth-object positions and renders
    4. ffmpeg stitches PNGs → silent .mp4, then muxes the audio back in

Outputs:
    renders/nixon_lipsync/nixon_lipsync_silent.mp4  — video only
    renders/nixon_lipsync/nixon_lipsync.mp4         — video + audio
"""

import math
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "marionette" / "src"))

from marionette import phonemes_to_visemes, text_to_phonemes, transcribe_words
from marionette.modal_render import app, render_single_frame, upload_to_volume


AUDIO_FILE  = "/Users/sanjeev/Documents/3d/shared/assets/audio/nixon_checkers_short.m4a"
BLEND_FILE  = "/Users/sanjeev/Documents/blenderclass/character_modeling/simple_animation.blend"
OUTPUT_DIR  = "/Users/sanjeev/Documents/3d/renders/nixon_lipsync"
VOLUME_PATH = "models/scenes/simple_animation.blend"

FPS = 12                     # lipsync reads fine at 12; halves render cost vs 24
RESOLUTION_PCT = 50          # 960x540 from 1920x1080
SAMPLES = 32                 # low — face has simple shading

# MOUTH_Open's original position — where the active mouth belongs on the face.
FACE_POS = (-0.641, -0.019, +2.435)

MOUTH_NAMES = ("MOUTH_Open", "MOUTH_Closed", "MOUTH_Triangle")
SHAPE_TO_MOUTH = {
    "Open":     "MOUTH_Open",
    "Closed":   "MOUTH_Closed",
    "Triangle": "MOUTH_Triangle",
}

# 12-shape Preston Blair → 3 available mouths.
VISEME_TO_SHAPE = {
    "REST": "Closed",  "MBP": "Closed",
    "FV":   "Triangle","TH":  "Triangle", "L":  "Triangle",
    "WQ":   "Triangle","S":   "Triangle", "etsh":"Triangle", "U": "Triangle",
    "AI":   "Open",    "E":   "Open",     "O":  "Open",
}


def build_timeline() -> list:
    """Transcribe → phonemes → per-frame mouth shape.

    Returns a list of shape names, one entry per frame [0, total_frames).
    """
    cache_path = Path(AUDIO_FILE).with_suffix(".words.json")
    print(f"Transcribing {Path(AUDIO_FILE).name} "
          f"({'cached' if cache_path.exists() else 'calling Whisper'})...")
    words = transcribe_words(AUDIO_FILE, cache_path=cache_path)
    if not words:
        raise RuntimeError("Whisper returned no words")
    duration = words[-1].end
    print(f"  {len(words)} words, {duration:.1f}s of audio")

    # Emit (time, shape) events spaced evenly across each word's phonemes,
    # then a Closed event at word.end so silences fall back to rest.
    # Sort by time only (stable), so at ties the next word's first phoneme
    # (inserted later) wins over the previous word's trailing Closed.
    events = []
    for w in words:
        cleaned = "".join(c for c in w.text if c.isalpha() or c == "'")
        if not cleaned:
            continue
        phones = text_to_phonemes(cleaned)
        if not phones:
            continue
        step = (w.end - w.start) / len(phones)
        for i, p in enumerate(phones):
            v = phonemes_to_visemes([p])[0]
            events.append((w.start + i * step, VISEME_TO_SHAPE[v.value]))
        events.append((w.end, "Closed"))
    events.sort(key=lambda e: e[0])

    # Sample forward: for each frame, the last event <= frame_time.
    total_frames = int(math.ceil(duration * FPS))
    timeline = []
    idx = 0
    current = "Closed"
    for f in range(total_frames):
        t = f / FPS
        while idx < len(events) and events[idx][0] <= t:
            current = events[idx][1]
            idx += 1
        timeline.append(current)

    counts = {s: timeline.count(s) for s in ("Open", "Triangle", "Closed")}
    print(f"  {total_frames} frames — Open={counts['Open']}, "
          f"Triangle={counts['Triangle']}, Closed={counts['Closed']}")
    return timeline


def build_setup_script(shape: str) -> str:
    """Blender-Python snippet: stack all mouths at the face position,
    unhide only the active one."""
    active = SHAPE_TO_MOUTH[shape]
    lines = ["import bpy", f"_face = {FACE_POS}"]
    for name in MOUTH_NAMES:
        hidden = "True" if name != active else "False"
        lines.append(f"_o = bpy.data.objects['{name}']")
        lines.append(f"_o.location = _face")
        lines.append(f"_o.hide_render = {hidden}")
    return "\n".join(lines)


def build_tasks(timeline: list) -> list:
    """One Modal task per frame."""
    tasks = []
    for i, shape in enumerate(timeline):
        cfg = {
            "engine": "CYCLES",
            "samples": SAMPLES,
            "device": "GPU",
            "denoising": True,
            "resolution_percentage": RESOLUTION_PCT,
            "format": "PNG",
            "setup_script": build_setup_script(shape),
        }
        tasks.append((i + 1, VOLUME_PATH, f"frame_{i:04d}.png", cfg))
    return tasks


def stitch_silent(input_dir: Path, output_mp4: Path):
    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(FPS),
        "-i", str(input_dir / "frame_%04d.png"),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        str(output_mp4),
    ]
    print(f"  ffmpeg → {output_mp4.name}")
    subprocess.run(cmd, check=True, capture_output=True)


def mux_audio(silent_mp4: Path, audio_file: str, output_mp4: Path):
    cmd = [
        "ffmpeg", "-y",
        "-i", str(silent_mp4),
        "-i", audio_file,
        "-c:v", "copy",
        "-c:a", "aac",
        "-shortest",
        str(output_mp4),
    ]
    print(f"  ffmpeg → {output_mp4.name}")
    subprocess.run(cmd, check=True, capture_output=True)


def main():
    for p, label in [(AUDIO_FILE, "audio"), (BLEND_FILE, "blend")]:
        if not Path(p).exists():
            print(f"Error: {label} file not found: {p}")
            sys.exit(1)

    output_path = Path(OUTPUT_DIR)
    output_path.mkdir(parents=True, exist_ok=True)

    timeline = build_timeline()

    print(f"\nUploading {Path(BLEND_FILE).name} → volume:{VOLUME_PATH}")
    upload_to_volume(BLEND_FILE, VOLUME_PATH, force=True)

    tasks = build_tasks(timeline)
    print(f"\nRendering {len(tasks)} frames on Modal — "
          f"{RESOLUTION_PCT}% of 1920x1080, CYCLES, {SAMPLES} samples, A10G GPU")

    start = time.time()
    with app.run():
        results = list(render_single_frame.starmap(tasks))
    print(f"\nRender wall time: {time.time() - start:.1f}s")

    saved = 0
    for r in results:
        job_id = r.get("frame_number")
        if not job_id:
            continue
        i = job_id - 1
        if r.get("success") and r.get("output_data"):
            (output_path / f"frame_{i:04d}.png").write_bytes(r["output_data"])
            saved += 1
        else:
            print(f"  FAILED frame {i}: {str(r.get('error', '?'))[:120]}")
    print(f"Saved {saved}/{len(tasks)} frames")

    if saved != len(tasks):
        print("Frame gaps detected; skipping stitch.")
        sys.exit(1)

    print("\nStitching video...")
    silent_mp4 = output_path / "nixon_lipsync_silent.mp4"
    final_mp4  = output_path / "nixon_lipsync.mp4"
    stitch_silent(output_path, silent_mp4)
    mux_audio(silent_mp4, AUDIO_FILE, final_mp4)

    print(f"\nDone.")
    print(f"  silent: {silent_mp4}")
    print(f"  audio:  {final_mp4}")


if __name__ == "__main__":
    main()
