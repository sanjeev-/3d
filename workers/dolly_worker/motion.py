"""Before/after videos of a proposed change to an animated file (a character's walk, a shot), so the filmmaker can
judge motion rather than one frame; and the motion check (dolly_core.motioncheck): foot slide, pops and flipped knees,
measured on the rig."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from dolly_core import motioncheck

from .blender import SCRIPTS, BlenderError, run
from .performance import _ffmpeg


def render_motion_video(blend: Path, workdir: Path, max_frames: int = 120) -> Path | None:
    frames = workdir / "frames"
    out = run(blend, SCRIPTS / "motion_preview.py", str(frames), str(max_frames), timeout=1800)
    line = next((l for l in out.splitlines() if l.startswith("DOLLY_MOTION ")), None)
    if not line:
        return None
    first = json.loads(line.split(" ", 1)[1])["first"]
    mp4 = workdir / "motion.mp4"
    _ffmpeg("-framerate", "24", "-start_number", str(first), "-i", str(frames / "%04d.png"), "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", str(mp4))
    return mp4


def run_change_motion(*, reporter, store, target: str, inputs: dict, old: str, new: str, max_frames: int = 120) -> dict:
    """Render ``target`` at ``old`` and at ``new`` (with the rest of ``inputs`` for its linked libraries)."""
    res = {"before": "", "after": ""}
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize({p: h for p, h in inputs.items() if p != target}, root)
        for i, (side, h) in enumerate((("before", old), ("after", new))):
            if not h:
                continue
            reporter.heartbeat(f"Rendering the {side} video", progress=0.1 + 0.45 * i)
            blend = root / target
            blend.parent.mkdir(parents=True, exist_ok=True)
            blend.write_bytes(store.get_bytes(h))
            work = Path(td) / side
            work.mkdir()
            mp4 = render_motion_video(blend, work, max_frames)
            if mp4 is None:
                return {"before": "", "after": "", "none": True}    # nothing in this file moves
            res[side] = store.put_file(mp4)[0]
    return res


def motion_check(blend: Path, workdir: Path, character: str = "", first: int = 0, last: int = 0, max_frames: int = 0) -> dict:
    """Measure the rig's animation in ``blend`` (a CHAR collection in a shot, or the file's own rig). Report only: a
    file with nothing to measure, or a Blender error, comes back as {"skipped": reason}, never as a failure."""
    workdir.mkdir(parents=True, exist_ok=True)
    samples = workdir / "motion_samples.json"
    try:
        log = run(blend, SCRIPTS / "motion_check.py", str(samples), character, str(first), str(last), str(max_frames), timeout=900)
    except (BlenderError, OSError) as err:
        return {"skipped": f"the motion check couldn't run: {str(err)[-300:]}"}
    line = next((l for l in log.splitlines() if l.startswith("DOLLY_MOTION_CHECK ")), None)
    info = json.loads(line.split(" ", 1)[1]) if line else {"skipped": "the motion check printed nothing"}
    if info.get("skipped") or not samples.exists():
        return {"skipped": info.get("skipped") or "no samples"}
    res = motioncheck.compact(motioncheck.check(json.loads(samples.read_text())))
    res.update(rig=info.get("rig"), action=info.get("action"))
    return res
