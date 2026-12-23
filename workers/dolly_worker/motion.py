"""Before/after videos of a proposed change to an animated file (a character's walk, a shot), so the filmmaker can
judge motion rather than one frame; the motion check (dolly_core.motioncheck): foot slide, pops and flipped knees,
measured on the rig; and motion tests (dolly_core.motiontests: a turn in place and a talk, proposed as new actions next
to a character's walk)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from dolly_core import motioncheck, motiontests, retarget

from .blender import SCRIPTS, BlenderError, Workspace, run
from .performance import _ffmpeg

FRAMING = {"turn": "full", "talk": "close"}          # how each motion test is filmed (motion_preview.py)


def render_motion_video(blend: Path, workdir: Path, max_frames: int = 120, action: str = "", framing: str = "") -> Path | None:
    """The file's motion as an MP4, or one of its actions (a motion test) filmed with ``framing``."""
    frames = workdir / "frames"
    out = run(blend, SCRIPTS / "motion_preview.py", str(frames), str(max_frames), action, framing, timeout=1800)
    line = next((l for l in out.splitlines() if l.startswith("DOLLY_MOTION ")), None)
    if not line:
        return None
    first = json.loads(line.split(" ", 1)[1])["first"]
    mp4 = workdir / "motion.mp4"
    _ffmpeg("-framerate", "24", "-start_number", str(first), "-i", str(frames / "%04d.png"), "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", str(mp4))
    return mp4


def run_change_motion(*, reporter, store, target: str, inputs: dict, old: str, new: str, max_frames: int = 120,
                      tests: dict | None = None) -> dict:
    """Render ``target`` at ``old`` and at ``new`` (with the rest of ``inputs`` for its linked libraries). ``tests``
    ({key: action name}): motion tests in the new version, each rendered too, as ``tests`` {key: video}."""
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
        if tests and new:
            res["tests"] = {}
            for i, (key, action) in enumerate(tests.items()):
                reporter.heartbeat(f"Rendering the {key} test", progress=0.6 + 0.35 * i / len(tests))
                work = Path(td) / f"test_{key}"
                work.mkdir()
                mp4 = render_motion_video(root / target, work, 400, action, FRAMING.get(key, ""))
                if mp4 is not None:
                    res["tests"][key] = store.put_file(mp4)[0]
    return res


def motion_check(blend: Path, workdir: Path, character: str = "", first: int = 0, last: int = 0, max_frames: int = 0,
                 action: str = "") -> dict:
    """Measure the rig's animation in ``blend`` (a CHAR collection in a shot, or the file's own rig; ``action``: one
    of its actions instead, e.g. a motion test). Report only: a file with nothing to measure, or a Blender error, comes
    back as {"skipped": reason}, never as a failure."""
    workdir.mkdir(parents=True, exist_ok=True)
    samples = workdir / "motion_samples.json"
    try:
        log = run(blend, SCRIPTS / "motion_check.py", str(samples), character, str(first), str(last), str(max_frames), action,
                  timeout=900)
    except (BlenderError, OSError) as err:
        return {"skipped": f"the motion check couldn't run: {str(err)[-300:]}"}
    line = next((l for l in log.splitlines() if l.startswith("DOLLY_MOTION_CHECK ")), None)
    info = json.loads(line.split(" ", 1)[1]) if line else {"skipped": "the motion check printed nothing"}
    if info.get("skipped") or not samples.exists():
        return {"skipped": info.get("skipped") or "no samples"}
    res = motioncheck.compact(motioncheck.check(json.loads(samples.read_text())))
    res.update(rig=info.get("rig"), action=info.get("action"))
    return res


def run_motion_tests(*, reporter, store, target: str, inputs: dict, fps: float = 24.0) -> dict:
    """A turn in place and a talk (dolly_core.motiontests) on a base model or a character, as new actions next to its
    walk, each measured by the motion check; a change to review (the videos follow, from change.motion)."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize(inputs, root)
        reporter.heartbeat("Building the turn and the talk on the rig", progress=0.1)
        try:
            tests = motiontests.motion_tests(retarget.rig_skeleton(), fps=fps)
        except ValueError as err:
            raise BlenderError(str(err)) from None
        plan = {"tests": {k: {"action": t["action"], "frames": t["frames"], "body": {"controls": t["body"]["controls"]},
                              "face": t["face"]} for k, t in tests.items()}}
        remote = None
        if os.environ.get("DOLLY_REMOTE_RENDER"):
            from .remote_render import make_remote_renderer
            remote = make_remote_renderer(store, inputs, target)
        ws = Workspace(root, target, remote_render=remote)
        try:
            reporter.heartbeat("Rendering the before frame", progress=0.2)
            before = ws.preview("before", view="three_quarter", size=(640, 800))
            pj = Path(td) / "tests.json"
            pj.write_text(json.dumps(plan))
            reporter.heartbeat("Keying the tests next to the walk", progress=0.35)
            out = run(ws.blend, SCRIPTS / "motion_tests.py", str(pj), timeout=1800)
            line = next((l for l in out.splitlines() if l.startswith("DOLLY_MOTION_TESTS ")), None)
            if not line:
                raise BlenderError(out[-3000:])
            rep = json.loads(line.split(" ", 1)[1])
            checks, steps = {}, []
            for i, (key, info) in enumerate(rep["tests"].items()):
                reporter.heartbeat(f"Measuring the {key} (foot slide, pops, knees)", progress=0.5 + 0.15 * i)
                m = motion_check(ws.blend, Path(td) / f"motion_{key}", action=info["action"])
                checks[key] = {"action": info["action"], "label": tests[key]["label"], "about": tests[key]["about"],
                               "frames": info["frames"], "motion": m}
                face = f", face keys on {len(info['face_meshes'])} meshes" if info["face_meshes"] else ""
                steps.append(f"added “{info['action']}” ({tests[key]['about']}): {info['frames']} frames, "
                             f"{info['channels']} rig channels{face}")
                if m.get("summary"):
                    steps.append(f"{tests[key]['label'].lower()} motion check: {m['summary']}")
            steps.append(f"the walk (“{rep['kept']}”) is unchanged and still the rig's action" if rep.get("kept")
                         else "the rig's own action is unchanged")
            reporter.heartbeat("Rendering the after frame", progress=0.85)
            after = ws.preview("after", view="three_quarter", size=(640, 800))
            new, _ = store.put_file(ws.blend)
            summary = "Motion tests: a turn in place and a talk, next to the walk, for review."
            item = {"path": target, "old": inputs[target], "new": new, "summary": summary, "steps": steps,
                    "preview_before": store.put_file(before)[0], "preview_after": store.put_file(after)[0],
                    "checks": {"motion_tests": checks}}
            reporter.emit("proposal", items=[item], summary=summary, message="Ready for review")
            return {"summary": summary, "tests": {k: {"action": c["action"], "frames": c["frames"],
                                                       "ok": c["motion"].get("ok")} for k, c in checks.items()}}
        finally:
            ws.cleanup()
