"""Performance jobs for a shot: transcribe dialogue audio, prepare a face take or reference video, capture body motion
from a reference video and make it into keyframes for the rig, and apply lip sync, a face take or body keyframes to a
character. All mechanical: nothing is invented."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from dolly_core import lipcheck
from dolly_core import performance as perf

from .blender import SCRIPTS, BlenderError, Workspace, run

FFMPEG = os.environ.get("DOLLY_FFMPEG", "ffmpeg")


def _ffmpeg(*args: str) -> None:
    r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", *args], capture_output=True, text=True, timeout=1800)
    if r.returncode:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-1500:]}")


def web_video(src: Path, out: Path, height: int = 720) -> Path:
    """H.264 MP4 (yuv420p, faststart) that every browser plays; iPhone takes are often HEVC."""
    _ffmpeg("-i", str(src), "-vf", f"scale=-2:'min({height},ih)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out))
    return out


def run_transcribe(*, reporter, store, audio: str, inputs: dict, lines: list) -> dict:
    """Whisper word timings for one audio file, lined up with the shot's dialogue lines."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store.materialize(inputs, root)
        reporter.heartbeat("Transcribing the audio (Whisper)", progress=0.3)
        try:
            got = perf.marionette("transcribe").transcribe_words(root / audio)
        except Exception as err:                            # noqa: BLE001 (say what to fix, not the raw API error)
            if type(err).__name__ in ("AuthenticationError", "PermissionDeniedError"):
                raise RuntimeError("OpenAI rejected the API key Dolly uses for Whisper. Update the Modal secret "
                                   "dolly-openai (OPENAI_API_KEY), then upload the audio again.") from None
            raise
        words = [{"text": w.text.strip(), "start": round(w.start, 3), "end": round(w.end, 3)} for w in got]
        a = perf.align(words, lines)
        return {"words": a["words"], "lines": a["lines"], "duration": words[-1]["end"] if words else 0}


def run_prepare_video(*, reporter, store, video: str, inputs: dict, audio: bool = True) -> dict:
    """A browser-playable copy of an uploaded take, and its audio as WAV (for the shot's sequencer)."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store.materialize(inputs, root)
        src = root / video
        reporter.heartbeat("Converting the video for the browser", progress=0.3)
        out = {"web": store.put_file(web_video(src, root / "web.mp4"))[0]}
        if audio:
            wav = root / "audio.wav"
            try:
                _ffmpeg("-i", str(src), "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(wav))
                out["audio"] = store.put_file(wav)[0]
            except RuntimeError:
                out["audio"] = None                          # a take without sound
        return out


def run_capture(*, reporter, store, video: str, inputs: dict, models: str) -> dict:
    """Body (and face) landmarks from a reference video, plus a skeleton overlay to watch in Dolly."""
    mocap = perf.marionette("mocap")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store.materialize(inputs, root)
        reporter.heartbeat("Tracking the performer (MediaPipe)", progress=0.2)
        overlay = root / "overlay_raw.mp4"
        clip = mocap.capture_video(root / video, pose_model=Path(models) / "pose.task", face_model=Path(models) / "face.task",
                                   overlay=overlay)
        cap = root / "capture.json"
        clip.save(cap)
        reporter.heartbeat("Encoding the overlay", progress=0.85)
        web = web_video(overlay, root / "overlay.mp4")
        rep = clip.report() if hasattr(clip, "report") else {}
        return {"capture": store.put_file(cap)[0], "overlay": store.put_file(web)[0],
                "frames": len(getattr(clip, "frames", []) or []), "report": rep if isinstance(rep, dict) else {}}


def run_retarget(*, reporter, store, capture: str, inputs: dict, fps: float, rig: dict, options: dict | None = None,
                 blend: str = "", character: str = "") -> dict:
    """Make keyframes: the capture's landmarks -> the rig controls' values per frame (dolly_core.retarget), stored as
    a blob (keys.json), tuned by ``options`` (trim, smoothing, foot_lock, hands_off_body, toes_clear). ``blend`` (with the files it
    links in ``inputs``) and ``character`` (its CHAR collection): where the character's mesh is, so the hands are kept
    off its real body (measured at the rest pose) rather than the skeleton's estimate. Nothing touches the shot until
    those keys are applied (run_apply kind="body")."""
    from dolly_core import retarget
    from .motion import rig_body
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store.materialize(inputs, root)
        reporter.heartbeat("Reading the capture", progress=0.1)
        cap = json.loads((root / capture).read_text())
        body, why = [], "no character file given"
        if blend and (retarget.tuning(options).get("hands_off_body")):
            reporter.heartbeat("Measuring the character's body", progress=0.2)
            body, why = rig_body(root / blend, root / "_body", character)
        reporter.heartbeat("Fitting the capture to the rig", progress=0.3)
        try:
            plan = retarget.retarget(cap, rig, fps=float(fps), body=body or None, **(options or {}))
        except ValueError as err:
            raise BlenderError(str(err)) from None
        if not body and why and plan["report"].get("body_from") == "skeleton":
            plan["report"]["body_note"] = why
        out = root / "keys.json"
        out.write_text(json.dumps(plan, separators=(",", ":")))
        return {"plan": store.put_file(out)[0], "report": plan["report"], "summary": retarget.summary(plan),
                "frames": plan["frames"], "options": plan["options"]}


def _apply_body(*, reporter, store, root: Path, target: str, inputs: dict, character: str, character_name: str,
                start_frame: int, plan: str, label: str, td: str) -> dict:
    """Body keyframes (keys.json from run_retarget) onto the character's rig controls; a change to review."""
    keys = json.loads((root / plan).read_text())
    n = int(keys["frames"])
    summary = (f"Body capture {label} on {character_name}: {len(keys['controls'])} rig controls, "
               f"frames {start_frame}–{start_frame + n - 1}.")
    remote = None
    if os.environ.get("DOLLY_REMOTE_RENDER"):
        from .remote_render import make_remote_renderer
        remote = make_remote_renderer(store, inputs, target)
    ws = Workspace(root, target, remote_render=remote)
    try:
        mid = start_frame + n // 2
        reporter.heartbeat("Rendering the before frame", progress=0.3)
        before = ws.preview("before", view="camera", size=(960, 540), frame=mid)
        pj = Path(td) / "keys.json"
        pj.write_text(json.dumps(keys))
        reporter.heartbeat(f"Keying {character_name}", progress=0.5)
        out = run(ws.blend, SCRIPTS / "apply_body.py", str(pj), character, str(start_frame), timeout=1800)
        line = next((l for l in out.splitlines() if l.startswith("DOLLY_BODY ")), None)
        if not line:
            raise BlenderError(out[-3000:])
        rep = json.loads(line.split(" ", 1)[1])
        reporter.heartbeat("Measuring the keyed motion (foot slide, pops, knees)", progress=0.7)
        from .motion import motion_check
        motion = motion_check(ws.blend, Path(td) / "motion", character=character, first=rep["start_frame"], last=rep["end_frame"])
        reporter.heartbeat("Rendering the after frame", progress=0.8)
        after = ws.preview("after", view="camera", size=(960, 540), frame=mid)
        new, _ = store.put_file(ws.blend)
        skipped = keys.get("report", {}).get("not_keyed") or {}
        item = {"path": target, "old": inputs[target], "new": new, "summary": summary,
                "steps": [f"keyed {rep['channels']} channels on {rep['rig']} ({', '.join(rep['controls'])})",
                          *([f"not keyed: {', '.join(sorted(skipped))}"] if skipped else []),
                          *(["IK targets follow the file's own hips (no feet in the capture)"] if rep.get("hips_from") == "file" else []),
                          *([f"cancelled the rig object's own travel ({rep['object_travel_m']:.2f} m) so the capture's steps land as performed"]
                            if rep.get("object_travel_m") else []),
                          *([f"motion check: {motion['summary']}"] if motion.get("summary") else [])],
                "preview_before": store.put_file(before)[0], "preview_after": store.put_file(after)[0],
                "checks": {"motion": motion}}
        reporter.emit("proposal", items=[item], summary=summary, message="Ready for review")
        return {"summary": summary, "frames": n, **rep, "motion": motion}
    finally:
        ws.cleanup()


def voice_loudness(path: Path) -> dict:
    """A take's loudness (dolly_core.lipcheck): read as a WAV, else decoded to one with ffmpeg (m4a, mp3, ...)."""
    import wave
    try:
        return lipcheck.wav_loudness(path.read_bytes())
    except (wave.Error, EOFError, ValueError):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "voice.wav"
            _ffmpeg("-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav))
            return lipcheck.wav_loudness(wav.read_bytes())


def _voice(audio: Path | None, words: list) -> dict:
    """The take's voice: its audio's loudness, else a stand-in from its words' timings."""
    if audio is not None and audio.exists():
        try:
            return dict(voice_loudness(audio), **{"from": "audio"})
        except (RuntimeError, OSError, ValueError):
            pass
    return lipcheck.from_words(words)


def follow_voice(audio: Path | None, words: list, fps: float, channels: dict, start_frame: int = 0) -> list[dict]:
    """Lip sync from words, made to follow the take's audio where it doesn't: the jaw opened on a loud stretch it
    stays shut through (a word the transcript missed, or timed off) and relaxed in a silence it hangs open in; the
    M/B/P closures kept. Changes ``channels["jawOpen"]`` in place; returns the stretches it changed. Only with audio."""
    voice = _voice(audio, words)
    if voice.get("from") != "audio" or "jawOpen" not in channels:
        return []
    jaw = channels["jawOpen"]
    keep = sorted({k + d for s0, e0, vis in perf.phoneme_events(words) if vis == "MBP"
                   for k in [int(round((s0 + e0) / 2 * fps))] for d in (-1, 0, 1)})
    new, fixed = lipcheck.follow(lipcheck.per_frame(voice, fps, len(jaw)), jaw, fps, keep=keep, first=start_frame)
    channels["jawOpen"] = new
    return fixed


def voice_check(audio: Path | None, words: list, fps: float, jaw: list, start_frame: int) -> dict:
    """The keyed jaw against the take's voice (its audio, else its words' timings), from ``start_frame`` (the take's
    t=0): a mouth shut on a loud sound or open in silence, named with its frames. Report only."""
    voice = _voice(audio, words)
    r = lipcheck.check(lipcheck.per_frame(voice, fps, len(jaw)), jaw, fps, first=start_frame)
    return {"from": voice.get("from", "audio"), "ok": r["ok"], "issues": r["issues"], "levels": r["levels"],
            "skipped": r.get("skipped"), "summary": lipcheck.summary(r)}


def run_apply(*, reporter, store, target: str, inputs: dict, kind: str, character: str, character_name: str, start_frame: int,
              fps: float, words: list | None = None, audio: str | None = None, csv: str | None = None,
              take_fps: float = 60.0, gains: dict | None = None, head: bool = True, label: str = "",
              plan: str | None = None) -> dict:
    """Lip sync (kind="lipsync": words -> mouth keys, plus the audio on the sequencer), a face take (kind="face":
    all 52 face channels, the head if it was tracked, plus the take's audio) or body keyframes (kind="body": the
    rig's controls from a capture's keys.json). The result is a change to review."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize(inputs, root)
        rel = lambda p: "//" + os.path.relpath(root / p, (root / target).parent)
        if kind == "body":
            return _apply_body(reporter=reporter, store=store, root=root, target=target, inputs=inputs, character=character,
                               character_name=character_name, start_frame=start_frame, plan=plan, label=label, td=td)
        if kind == "lipsync":
            reporter.heartbeat("Working out mouth shapes from the words", progress=0.15)
            frames, ch = perf.lipsync_channels(words or [], fps)
            if not frames:
                raise BlenderError("The transcript has no words to lip sync.")
            followed = follow_voice(root / audio if audio else None, words or [], fps, ch, start_frame)
            plan = {"face": {"channels": ch, "replace": list(perf.MOUTH_CHANNELS)}, "head": None}
            summary = f"Lip sync for {character_name} from {label} ({len(words)} words, frames {start_frame}–{start_frame + frames - 1})."
        elif kind == "face":
            reporter.heartbeat("Reading the face take", progress=0.15)
            t = perf.face_take_channels(root / csv, fps=fps, take_fps=take_fps, gains=gains or perf.DEFAULT_FACE_GAINS)
            frames = t["frames"]
            plan = {"face": {"channels": t["channels"], "replace": list(t["channels"])},
                    "head": {"bone": "C Head 1", "rotations": t["head"]} if head and t["head"] else None}
            summary = (f"Face take {label} on {character_name}: 52 face channels" + (", head rotation" if plan["head"] else "")
                       + f", frames {start_frame}–{start_frame + frames - 1}.")
        else:
            raise ValueError(f"unknown performance {kind!r}")
        strip = (f"Dialogue • {label}" if kind == "lipsync" else f"Take • {Path(label).stem}")[:60]
        plan.update(character=character, start_frame=start_frame,
                    sound={"path": rel(audio), "name": strip, "channel": 2 if kind == "lipsync" else 3} if audio else None)
        remote = None
        if os.environ.get("DOLLY_REMOTE_RENDER"):
            from .remote_render import make_remote_renderer
            remote = make_remote_renderer(store, inputs, target)
        ws = Workspace(root, target, remote_render=remote)
        try:
            jaw = plan["face"]["channels"].get("jawOpen") or [0]
            mid = start_frame + max(range(len(jaw)), key=jaw.__getitem__)      # compare at the widest mouth
            reporter.heartbeat("Rendering the before frame", progress=0.3)
            before = ws.preview("before", view="camera", size=(960, 540), frame=mid)
            pj = Path(td) / "plan.json"
            pj.write_text(json.dumps(plan))
            reporter.heartbeat(f"Keying {character_name}", progress=0.5)
            out = run(ws.blend, SCRIPTS / "apply_performance.py", str(pj), timeout=1800)
            line = next((l for l in out.splitlines() if l.startswith("DOLLY_PERFORMANCE ")), None)
            if not line:
                raise BlenderError(out[-3000:])
            rep = json.loads(line.split(" ", 1)[1])
            reporter.heartbeat("Rendering the after frame", progress=0.8)
            after = ws.preview("after", view="camera", size=(960, 540), frame=mid)
            new, _ = store.put_file(ws.blend)
            lips = []
            if kind == "lipsync":
                lr = perf.lipsync_report(words or [], fps, plan["face"]["channels"])
                lips = [f"lips close on {lr['closed']} of {len(lr['closures'])} M/B/P sounds; the most any mouth shape moves "
                        f"in a frame is {lr['max_step']:.2f} (shapes blend into each other, the jaw leads the lips)"]
                reporter.heartbeat("Checking the mouth against the voice", progress=0.9)
                lr["voice"] = voice_check(root / audio if audio else None, words or [], fps,
                                          plan["face"]["channels"]["jawOpen"], start_frame)
                if followed:
                    lr["voice"]["followed"] = followed
                    lips.append(f"the jaw made to follow the audio on {len(followed)} stretch{'es' if len(followed) != 1 else ''} "
                                "where the words alone missed it: " + "; ".join(i["text"] for i in followed))
                lips.append(f"against the voice ({'its audio' if lr['voice']['from'] == 'audio' else 'the words, no audio'}): "
                            f"{lr['voice']['summary']}")
            item = {"path": target, "old": inputs[target], "new": new, "summary": summary,
                    "steps": [f"keyed {len(rep['meshes'])} face mesh(es)", *(["keyed the head"] if rep["head"] else []),
                              *([f"added sound strip {rep['sound']}"] if rep["sound"] else []), *lips],
                    "preview_before": store.put_file(before)[0], "preview_after": store.put_file(after)[0]}
            if kind == "lipsync":
                item["checks"] = {"lipsync": lr}
            elif kind == "face" and audio and "jawOpen" in plan["face"]["channels"]:
                # the take's jaw against the take's own audio: a take applied off its sound, or drifting, is named
                reporter.heartbeat("Checking the mouth against the take's audio", progress=0.9)
                v = voice_check(root / audio, [], fps, plan["face"]["channels"]["jawOpen"], start_frame)
                if v["from"] == "audio":
                    item["checks"] = {"lipsync": {"voice": v}}
                    item["steps"].append(f"against the take's audio: {v['summary']}")
            reporter.emit("proposal", items=[item], summary=summary, message="Ready for review")
            return {"summary": summary, "frames": frames, **rep}
        finally:
            ws.cleanup()
