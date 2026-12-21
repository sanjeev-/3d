"""Rendering a shot (EEVEE on GPUs, in chunks) and encoding it for Dolly and for DaVinci Resolve.

A chunk renders a contiguous frame range in one container, so it pays EEVEE's shader compile once (~2 min, then
~3 s a frame on an L4). The shot job splits the range, renders the chunks in parallel, mixes the audio down, and
encodes: an H.264 MP4 to watch in Dolly, and a ProRes 422 HQ .mov with the audio for Resolve.
"""
from __future__ import annotations

import math
import shutil
import tempfile
from pathlib import Path

from .blender import SCRIPTS, BlenderError, run
from .performance import _ffmpeg

MAX_CHUNKS = 8                      # the account allows 10 GPUs; leave room for the warm Look/preview function


def chunks(first: int, last: int, min_size: int = 24, step: int = 1) -> list[tuple[int, int]]:
    """Contiguous spans for the GPU containers. With step 2 (on twos) every span is an even number of frames, so each
    one starts on a drawing (first, first + 2, ...)."""
    n = last - first + 1
    size = max(min_size, math.ceil(n / MAX_CHUNKS))
    size += (size % step) if step > 1 else 0
    return [(a, min(last, a + size - 1)) for a in range(first, last + 1, size)]


def drawings(first: int, last: int, step: int = 1) -> list[int]:
    """The frames that are rendered: all of them, or on twos every other one from the shot's first frame."""
    return list(range(first, last + 1, max(1, step)))


def held(first: int, last: int, step: int = 1) -> dict[int, int]:
    """Each frame of the shot -> the drawing it shows (itself, or on twos the drawing before it)."""
    return {f: first + (f - first) // step * step for f in range(first, last + 1)}


def run_chunk(*, store, target: str, inputs: dict, first: int, last: int, quality: str, step: int = 1) -> dict:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize(inputs, root)
        out = Path(td) / "frames"
        out.mkdir()
        log = run(root / target, SCRIPTS / "render_frames.py", str(out), str(first), str(last), quality, str(step), timeout=3600)
        try:                                                 # Blender's gpu module isn't there in background mode
            import subprocess
            gpu = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True,
                                 text=True, timeout=10).stdout.strip() or "no NVIDIA GPU"
        except (OSError, subprocess.SubprocessError):
            gpu = "no NVIDIA GPU"
        frames = {}
        for f in sorted(out.glob("frame_*.png")):
            frames[int(f.stem.split("_")[1])] = store.put_file(f)[0]
        if sorted(frames) != drawings(first, last, step):
            raise BlenderError(f"chunk {first}-{last} wrote {len(frames)} frames\n{log[-2000:]}")
        return {"first": first, "last": last, "frames": frames, "gpu": gpu}


def run_shot(*, reporter, store, target: str, inputs: dict, first: int, last: int, fps: float, quality: str,
             render_chunks, on_twos: bool = False) -> dict:
    """``render_chunks(list of (first, last)[, step]) -> iterator of chunk results`` (in any order): on Modal, the GPU
    function's starmap; in tests, local calls.

    ``on_twos`` (Style's "animate on twos", or the Render checkbox): only every other frame is rendered (the shot's
    first frame, then every second one), and each is held for two frames, so a 48-frame shot is 24 drawings. The
    frame rate, the length and the sound stay as they are (the audio is mixed at the shot's own rate)."""
    step = 2 if on_twos else 1
    spans = chunks(first, last, step=step)
    todo = len(drawings(first, last, step))
    reporter.heartbeat(f"Rendering {todo} {'drawings (on twos)' if on_twos else 'frames'} in {len(spans)} chunk(s)", progress=0.03)
    frames, gpus = {}, set()
    for k, res in enumerate(render_chunks(spans, step) if on_twos else render_chunks(spans), 1):
        frames.update({int(f): h for f, h in res["frames"].items()})
        gpus.add(res["gpu"])
        reporter.heartbeat(f"Rendered {len(frames)} of {todo} {'drawings' if on_twos else 'frames'}", progress=0.05 + 0.75 * k / len(spans))
    shows = held(first, last, step)
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root = td / "project"
        store.materialize(inputs, root)
        seq = td / "seq"
        seq.mkdir()
        for i, f in enumerate(range(first, last + 1)):
            store.get_file(frames[shows[f]], seq / f"{i:05d}.png")
        reporter.heartbeat("Mixing the audio", progress=0.82)
        wav = td / "audio.wav"
        mix = run(root / target, SCRIPTS / "mixdown.py", str(wav), str(first), str(last))
        has_audio = "DOLLY_MIXDOWN ok" in mix and wav.exists()
        audio_in = ["-i", str(wav)] if has_audio else []
        reporter.heartbeat("Encoding the MP4 and the ProRes .mov", progress=0.88)
        mp4, mov = td / "render.mp4", td / "render.mov"
        _ffmpeg("-framerate", str(fps), "-i", str(seq / "%05d.png"), *audio_in, "-c:v", "libx264", "-preset", "medium",
                "-crf", "18", "-pix_fmt", "yuv420p", *(["-c:a", "aac", "-b:a", "192k"] if has_audio else []),
                "-shortest" if has_audio else "-an", "-movflags", "+faststart", str(mp4))
        _ffmpeg("-framerate", str(fps), "-i", str(seq / "%05d.png"), *audio_in, "-c:v", "prores_ks", "-profile:v", "3",
                "-pix_fmt", "yuv422p10le", "-vendor", "apl0", *(["-c:a", "pcm_s16le"] if has_audio else ["-an"]),
                "-timecode", "00:00:00:00", str(mov))
        poster = seq / f"{(last - first) // 2:05d}.png"
        head = poster.read_bytes()[16:24]                    # PNG IHDR: width, height
        width, height = int.from_bytes(head[:4], "big"), int.from_bytes(head[4:], "big")
        out = {"mp4": store.put_file(mp4)[0], "mov": store.put_file(mov)[0], "wav": store.put_file(wav)[0] if has_audio else None,
               "poster": store.put_file(poster)[0], "frames": last - first + 1, "first": first, "last": last, "fps": fps,
               "quality": quality, "gpus": sorted(gpus), "mov_bytes": mov.stat().st_size, "width": width, "height": height,
               "on_twos_applied": on_twos, "drawings": len(frames)}
        shutil.rmtree(seq, ignore_errors=True)
        return out
