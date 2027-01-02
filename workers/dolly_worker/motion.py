"""Before/after videos of a proposed change to an animated file (a character's walk, a shot), so the filmmaker can
judge motion rather than one frame; the motion check (dolly_core.motioncheck): foot slide, pops and flipped knees,
measured on the rig; and motion tests (dolly_core.motiontests: a turn in place and a talk, proposed as new actions next
to a character's walk)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from dolly_core import contactease, eyes, lipcheck, motioncheck, motiontests, retarget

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


def test_voice(key: str) -> dict | None:
    """The voice a motion test speaks, for the lip sync check: the talk's line from its words (it has no audio),
    from the test's first frame."""
    if key != "talk":
        return None
    return dict(lipcheck.from_words(motiontests.talk_words()), start=1)


def motion_check(blend: Path, workdir: Path, character: str = "", first: int = 0, last: int = 0, max_frames: int = 0,
                 action: str = "", voice: dict | None = None) -> dict:
    """Measure the rig's animation in ``blend`` (a CHAR collection in a shot, or the file's own rig; ``action``: one
    of its actions instead, e.g. a motion test). ``voice`` (dolly_core.lipcheck loudness with ``start``, the frame of
    its t=0): the mouth is judged against it too. Report only: a file with nothing to measure, or a Blender error,
    comes back as {"skipped": reason}, never as a failure."""
    info, samples = sample_motion(blend, workdir, character, first, last, max_frames, action)
    if info.get("skipped"):
        return {"skipped": info["skipped"]}
    if voice:
        samples["voice"] = voice
    res = motioncheck.compact(motioncheck.check(samples))
    res.update(rig=info.get("rig"), action=info.get("action"))
    return res


def sample_motion(blend: Path, workdir: Path, character: str = "", first: int = 0, last: int = 0, max_frames: int = 0,
                  action: str = "") -> tuple[dict, dict]:
    """motion_check.py's samples of ``blend`` (joints, and the face's eye channels and head yaw when it has them):
    (info, samples), or ({"skipped": reason}, {})."""
    workdir.mkdir(parents=True, exist_ok=True)
    samples = workdir / "motion_samples.json"
    try:
        log = run(blend, SCRIPTS / "motion_check.py", str(samples), character, str(first), str(last), str(max_frames), action,
                  timeout=900)
    except (BlenderError, OSError) as err:
        return {"skipped": f"the motion check couldn't run: {str(err)[-300:]}"}, {}
    line = next((l for l in log.splitlines() if l.startswith("DOLLY_MOTION_CHECK ")), None)
    info = json.loads(line.split(" ", 1)[1]) if line else {"skipped": "the motion check printed nothing"}
    if info.get("skipped") or not samples.exists():
        return {"skipped": info.get("skipped") or "no samples"}, {}
    return info, json.loads(samples.read_text())


def rig_body(blend: Path, workdir: Path, character: str = "") -> tuple[list, str]:
    """The character's torso and thighs as capsules, measured from its mesh at the rest pose in the rig's armature
    space (motion_check.py, mode "body"): (parts, "") or ([], why not)."""
    workdir.mkdir(parents=True, exist_ok=True)
    dest = workdir / "rig_body.json"
    try:
        log = run(blend, SCRIPTS / "motion_check.py", str(dest), character, "", "", "", "", "body", timeout=600)
    except (BlenderError, OSError) as err:
        return [], f"the body couldn't be measured: {str(err)[-300:]}"
    line = next((l for l in log.splitlines() if l.startswith("DOLLY_MOTION_CHECK ")), None)
    info = json.loads(line.split(" ", 1)[1]) if line else {"skipped": "the body measure printed nothing"}
    if info.get("skipped") or not dest.exists():
        return [], info.get("skipped") or "no body parts"
    return json.loads(dest.read_text())["body"], ""


def run_eyes(*, reporter, store, target: str, inputs: dict, character: str = "", character_name: str = "", seed: int = 7) -> dict:
    """Blinks and eye movement (dolly_core.eyes) on a character in a shot (``character``: its CHAR collection) or in a
    character / base-model file, as an additive NLA layer over its face; measured (the stare check) before and after;
    a change to review."""
    who = character_name or "the character"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize(inputs, root)
        remote = None
        if os.environ.get("DOLLY_REMOTE_RENDER"):
            from .remote_render import make_remote_renderer
            remote = make_remote_renderer(store, inputs, target)
        ws = Workspace(root, target, remote_render=remote)
        try:
            reporter.heartbeat(f"Reading {who}'s eyes and head", progress=0.1)
            info, samples = sample_motion(ws.blend, Path(td) / "before", character)
            if info.get("skipped"):
                raise BlenderError(f"Can't read {who}'s motion: {info['skipped']}")
            if not samples.get("face"):
                raise BlenderError(f"{who} has no ARKit eye shape keys (eyeBlinkLeft), so the eyes can't be driven yet.")
            before_check = motioncheck.check(samples)
            n = len(next(iter(samples["face"].values())))
            layer = eyes.eye_layer({"frames": n, "face": samples["face"], "head_yaw": samples.get("head_yaw")},
                                   fps=float(samples.get("fps") or 24), seed=seed)
            rep = layer["report"]
            if not layer["channels"]:
                raise BlenderError(eyes.summary(rep))
            first = int(samples.get("first", 1))
            moments = rep["completed"] + rep["added"]
            frame = first + (min(moments) if moments else n // 2)          # compare at a blink
            cam = "camera" if target.startswith("scenes/") else "three_quarter"
            reporter.heartbeat("Rendering the before frame", progress=0.3)
            before = ws.preview("before", view=cam, size=(960, 540) if cam == "camera" else (640, 800), frame=frame)
            pj = Path(td) / "eyes.json"
            pj.write_text(json.dumps({"start_frame": first, "channels": layer["channels"]}))
            reporter.heartbeat("Layering the eyes over the face", progress=0.5)
            out = run(ws.blend, SCRIPTS / "apply_eyes.py", str(pj), character, timeout=1800)
            line = next((l for l in out.splitlines() if l.startswith("DOLLY_EYES ")), None)
            if not line:
                raise BlenderError(out[-3000:])
            applied = json.loads(line.split(" ", 1)[1])
            reporter.heartbeat("Measuring the eyes again", progress=0.7)
            after_info, after_samples = sample_motion(ws.blend, Path(td) / "after", character)
            motion = motioncheck.compact(motioncheck.check(after_samples)) if after_samples else {"skipped": after_info.get("skipped")}
            motion.update(rig=after_info.get("rig"), action=after_info.get("action"))
            reporter.heartbeat("Rendering the after frame", progress=0.85)
            after = ws.preview("after", view=cam, size=(960, 540) if cam == "camera" else (640, 800), frame=frame)
            new, _ = store.put_file(ws.blend)
            stare = lambda r: [i["text"] for i in r.get("issues", []) if i["kind"] in ("dead_stare", "fixed_eyes")]
            summary = f"Blinks and eye movement for {who}: {eyes.summary(rep)}"
            steps = [eyes.summary(rep), rep["eyes"],
                     f"an additive NLA track “Eyes • Dolly” on {len(applied['meshes'])} face meshes, above the face's own keys"
                     + (f" (moved, unchanged, to the track “Face”: {', '.join(sorted(set(applied['pushed_down'])))})" if applied["pushed_down"] else "")
                     + "; mute it to see the face without it",
                     f"before: {'; '.join(stare(before_check)) or 'no dead stare'}; after: {'; '.join(stare(motion)) or 'no dead stare'}"]
            item = {"path": target, "old": inputs[target], "new": new, "summary": summary, "steps": steps,
                    "preview_before": store.put_file(before)[0], "preview_after": store.put_file(after)[0],
                    "checks": {"motion": motion, "eyes": {"report": rep, "before": before_check.get("eyes"), "after": motion.get("eyes"),
                                                          "frame": frame}}}
            reporter.emit("proposal", items=[item], summary=summary, message="Ready for review")
            return {"summary": summary, "report": rep, "frame": frame}
        finally:
            ws.cleanup()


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
                m = motion_check(ws.blend, Path(td) / f"motion_{key}", action=info["action"], voice=test_voice(key))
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


def run_contact_ease(*, reporter, store, target: str, inputs: dict) -> dict:
    """The walk's feet eased into their contacts (dolly_core.contactease) on a base model or a character: the foot
    controllers re-keyed in the few frames before each heel strike where the knee jolts, and between the strike and
    each forefoot landing that slaps, measured by the motion check before and after; a change to review (the videos follow, from change.motion). A walk with nothing to ease
    proposes nothing."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize(inputs, root)
        ws = Workspace(root, target, remote_render=_remote(store, inputs, target))
        try:
            reporter.heartbeat("Measuring the walk", progress=0.1)
            info, samples = sample_motion(ws.blend, Path(td) / "before", "")
            if info.get("skipped"):
                return {"summary": f"Nothing to ease: {info['skipped']}", "eased": 0}
            before = motioncheck.compact(motioncheck.check(samples))
            cj = Path(td) / "controls.json"
            out = run(ws.blend, SCRIPTS / "contact_ease.py", "read", str(cj), timeout=600)
            line = next((l for l in out.splitlines() if l.startswith("DOLLY_CONTACT_EASE ")), None)
            read = json.loads(line.split(" ", 1)[1]) if line else {"skipped": "the walk's feet couldn't be read"}
            if read.get("skipped"):
                return {"summary": f"Nothing to ease: {read['skipped']}", "eased": 0}
            controls = json.loads(cj.read_text())
            if controls["action"] != info.get("action"):
                return {"summary": "Nothing to ease: the motion check and the feet read different actions", "eased": 0}
            p = contactease.plan(samples, controls["controls"])
            eased = [s for s in p["strikes"] if not s.get("skipped")]
            lowered = [f for f in p["flats"] if not f.get("skipped")]
            if not eased and not lowered:
                return {"summary": f"Nothing to ease: {contactease.summary(p)}", "eased": 0, "strikes": p["strikes"],
                        "flats": p["flats"]}
            reporter.heartbeat("Rendering the before frame", progress=0.25)
            first = (eased or lowered)[0]                     # mid-approach: the contact itself keeps its keys
            frame = (first["frames"][0] + first["frames"][1] + 1) // 2
            before_png = ws.preview("before", view="side", size=(640, 800), frame=frame)
            pj = Path(td) / "plan.json"
            pj.write_text(json.dumps({"action": controls["action"], "bones": p["bones"]}))
            reporter.heartbeat("Easing the feet into each heel strike", progress=0.4)
            out = run(ws.blend, SCRIPTS / "contact_ease.py", "apply", str(pj), timeout=600)
            line = next((l for l in out.splitlines() if l.startswith("DOLLY_CONTACT_EASE ")), None)
            if not line or json.loads(line.split(" ", 1)[1]).get("skipped"):
                raise BlenderError(out[-3000:])
            reporter.heartbeat("Measuring the walk again", progress=0.6)
            _, after_samples = sample_motion(ws.blend, Path(td) / "after", "")
            after = motioncheck.compact(motioncheck.check(after_samples))
            after.update(rig=info.get("rig"), action=info.get("action"))
            for s in eased:
                s["jolt_after"] = contactease.jolt_near(after_samples, s["side"], s["frame"])
            for f in lowered:
                f["mm_after"] = contactease.drop_at(after_samples, f["side"], f["frame"])
            reporter.heartbeat("Rendering the after frame", progress=0.8)
            after_png = ws.preview("after", view="side", size=(640, 800), frame=frame)
            new, _ = store.put_file(ws.blend)
            pops = lambda m: [i["text"] for i in m.get("issues", []) if i["kind"] == "joint_pop" and "knee" in i["joint"]]
            slide = lambda m: max((f.get("max_slide_mm", 0) for f in m.get("feet", {}).values()), default=0)
            slaps = lambda m: [i["text"] for i in m.get("issues", []) if i["kind"] == "foot_slap"]
            what = [f"the knees through {len(eased)} heel strike{'s' if len(eased) != 1 else ''}"] if eased else []
            what += [f"the forefoot into {len(lowered)} landing{'s' if len(lowered) != 1 else ''}"] if lowered else []
            summary = f"The walk's feet eased into their contacts ({' and '.join(what)}), for review."
            side = lambda x: motioncheck.SIDE_WORD[x["side"]]
            steps = [contactease.summary(p)]
            if eased:
                steps.append("the knee's jolt at each strike (°/frame, frame to frame): " + ", ".join(
                    f"{side(s)} {s['frame']}: {s['jolt']:.0f} → {s['jolt_after']:.0f}" if s.get("jolt_after") is not None
                    else f"{side(s)} {s['frame']}: {s['jolt']:.0f}" for s in eased))
            if lowered:
                steps.append("the forefoot's drop into its landing (mm in the last frame): " + ", ".join(
                    f"{side(f)} {f['frame']}: {f['mm']:.0f} → {f['mm_after']:.0f}" if f.get("mm_after") is not None
                    else f"{side(f)} {f['frame']}: {f['mm']:.0f}" for f in lowered))
            steps += [f"knee pops before: {'; '.join(pops(before)) or 'none'}; after: {'; '.join(pops(after)) or 'none'}",
                      f"foot slaps before: {len(slaps(before))}; after: {'; '.join(slaps(after)) or 'none'}",
                     f"feet: the most a planted heel or ball moves is {slide(before):.0f} mm before, {slide(after):.0f} mm after"]
            item = {"path": target, "old": inputs[target], "new": new, "summary": summary, "steps": steps,
                    "preview_before": store.put_file(before_png)[0], "preview_after": store.put_file(after_png)[0],
                    "checks": {"motion": after, "contact_ease": {"strikes": eased, "flats": lowered, "window": p["window"],
                                                                 "before": before.get("summary", "")}}}
            reporter.emit("proposal", items=[item], summary=summary, message="Ready for review")
            return {"summary": summary, "eased": len(eased) + len(lowered), "strikes": eased, "flats": lowered,
                    "ok": after.get("ok")}
        finally:
            ws.cleanup()


def _remote(store, inputs, target):
    if not os.environ.get("DOLLY_REMOTE_RENDER"):
        return None
    from .remote_render import make_remote_renderer
    return make_remote_renderer(store, inputs, target)
