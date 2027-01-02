"""Dolly's Modal workers. Deploy from workers/:  ../.venv-dolly/bin/python -m modal deploy app.py

Secrets: dolly-dev-aws (S3 + SQS, scoped IAM user), dolly-claude-oauth (CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`: all Claude use, billed to the Claude subscription), dolly-anthropic (ANTHROPIC_API_KEY: fallback)
and dolly-openai (OPENAI_API_KEY: Codex). Blender agents run only through harnesses (Claude Code or Codex) using
Dolly's MCP tools. The Anthropic API is used only for script features that don't touch Blender (shot breakdowns).

GPU only where it's needed: agent jobs (thinking, inspecting, bpy edits) run on CPU and send each EEVEE render to
render_png, a GPU function kept warm between calls. Preview jobs are renders, so they run on the GPU directly.
"""
import time

import modal

app = modal.App("dolly-workers")

BLENDER_VERSION = "5.1.1"          # keep in step with the local Blender (marionette/modal_render.py, modal-render skill)
_SERIES = BLENDER_VERSION.rsplit(".", 1)[0]

light = (modal.Image.debian_slim(python_version="3.12").pip_install("boto3==1.35.99")
         .add_local_python_source("dolly_worker"))

blender = (
    modal.Image.from_registry("ubuntu:24.04", add_python="3.12")
    .run_commands("apt-get update")
    .apt_install("wget", "xz-utils", "ca-certificates", "libegl1", "libgl1", "libglvnd0", "libglx0", "libopengl0",
                 "libglu1-mesa", "libsm6", "libxi6", "libxrender1", "libxkbcommon0", "libxxf86vm1", "libxfixes3",
                 "libx11-6", "libgomp1", "libvulkan1")
    .run_commands(
        f"wget -q https://download.blender.org/release/Blender{_SERIES}/blender-{BLENDER_VERSION}-linux-x64.tar.xz -O /tmp/b.tar.xz",
        "tar -xf /tmp/b.tar.xz -C /opt/", f"mv /opt/blender-{BLENDER_VERSION}* /opt/blender", "rm /tmp/b.tar.xz",
        "ln -s /opt/blender/blender /usr/local/bin/blender")
    # EEVEE headless on the NVIDIA GPU (otherwise it falls back to llvmpipe)
    .env({"NVIDIA_DRIVER_CAPABILITIES": "all", "__EGL_VENDOR_LIBRARY_DIRS": "/usr/share/glvnd/egl_vendor.d",
          "DOLLY_BLENDER": "/usr/local/bin/blender", "DOLLY_AWS_PROFILE": ""})
    .run_commands("mkdir -p /usr/share/glvnd/egl_vendor.d && echo '{\"file_format_version\":\"1.0.0\",\"ICD\":"
                  "{\"library_path\":\"libEGL_nvidia.so.0\"}}' > /usr/share/glvnd/egl_vendor.d/10_nvidia.json")
    # computer use: GUI Blender on a virtual X screen with software OpenGL (Mesa llvmpipe), xdotool input, ImageMagick screenshots
    .apt_install("xvfb", "xdotool", "imagemagick", "libgl1-mesa-dri", "mesa-utils", "libxkbcommon-x11-0", "libxrandr2",
                 "libxinerama1", "libxcursor1", "libxext6", "libwayland-client0", "libdecor-0-0", "libdbus-1-3",
                 "libfontconfig1", "libfreetype6")
    .apt_install("nodejs", "npm")                                        # agent harnesses (node >= 18; ubuntu 24.04 has 18)
    .run_commands("npm install -g @anthropic-ai/claude-code@2.1.352 @openai/codex@0.179.0")
    .pip_install("boto3==1.35.99", "click==8.1.8", "mcp==2.3.0")       # mcp: the Dolly MCP server both harnesses use
    # performance: ffmpeg (audio/video), phonemes for lip sync, marionette's face/phoneme modules (loaded by path)
    .run_commands("apt-get update")
    .apt_install("ffmpeg")
    .pip_install("g2p_en==2.1.0", "numpy==1.26.4")
    .run_commands("python -c \"import nltk; [nltk.download(p, quiet=True) for p in ('averaged_perceptron_tagger_eng', 'cmudict')]\"")
    .env({"DOLLY_MARIONETTE_SRC": "/opt/marionette"})
)


def _code_only(p) -> bool:
    """Skip all but Python and data files (dolly_core/rigs/*.json: the rig skeletons the body retarget reads)."""
    return p.suffix not in (".py", ".json") or "__pycache__" in p.parts


def with_code(image: modal.Image) -> modal.Image:
    """Dolly's code, added last (mounted at startup, so code changes don't rebuild the image)."""
    return (image.add_local_dir("../marionette/src/marionette", "/opt/marionette")
            .add_local_python_source("dolly_worker", "dolly_core", ignore=_code_only))


blender_base = blender                     # without Dolly's code: workers/nightly.py builds on it
blender = with_code(blender_base)

# body capture from video: MediaPipe pose + face landmarkers (official model files), ffmpeg for browser-playable video
_MP = "https://storage.googleapis.com/mediapipe-models"
vision = (
    modal.Image.from_registry("ubuntu:24.04", add_python="3.12").run_commands("apt-get update")
    .apt_install("ffmpeg", "libgl1", "libglib2.0-0t64", "ca-certificates")
    .pip_install("boto3==1.35.99", "mediapipe==0.10.21", "opencv-python-headless==4.10.0.84", "numpy==1.26.4", "pydantic==2.10.6")
    .run_commands("mkdir -p /opt/models",
                  f"python -c \"import urllib.request as u; u.urlretrieve('{_MP}/pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task', '/opt/models/pose.task'); u.urlretrieve('{_MP}/face_landmarker/face_landmarker/float16/latest/face_landmarker.task', '/opt/models/face.task')\"")
    .env({"DOLLY_MARIONETTE_SRC": "/opt/marionette", "DOLLY_AWS_PROFILE": ""})
    .add_local_dir("../marionette/src/marionette", "/opt/marionette")
    .add_local_python_source("dolly_worker", "dolly_core")
)

# script features (shot breakdowns, script doctor): the Anthropic API, no Blender. Allowed: they don't touch Blender.
text = (modal.Image.debian_slim(python_version="3.12").pip_install("boto3==1.35.99", "anthropic==2.22.0", "openai==1.82.0")
        .env({"DOLLY_MARIONETTE_SRC": "/opt/marionette", "DOLLY_AWS_PROFILE": ""})
        .add_local_dir("../marionette/src/marionette", "/opt/marionette")
        .add_local_python_source("dolly_worker", "dolly_core"))

AWS = modal.Secret.from_name("dolly-dev-aws")
ANTHROPIC = modal.Secret.from_name("dolly-anthropic")
OPENAI = modal.Secret.from_name("dolly-openai")
# the owner's Claude subscription (claude setup-token): Claude Code uses it in preference to the API key
CLAUDE_OAUTH = modal.Secret.from_name("dolly-claude-oauth")


@app.function(image=light, secrets=[AWS], timeout=1800)
def demo_sleep(job_id: str, steps: int = 10, step_seconds: float = 3.0, fail_at: int = 0, go_silent_at: int = 0):
    """Exercises the job pipeline (heartbeats, cancel, stuck detection) without doing real work."""
    from dolly_worker.events import job
    with job(job_id, steps=steps) as r:
        for i in range(1, steps + 1):
            r.inbox()
            time.sleep(step_seconds)
            if fail_at and i == fail_at:
                raise RuntimeError(f"demo failure at step {i}")
            if go_silent_at and i >= go_silent_at:
                continue
            r.heartbeat(f"step {i} of {steps}", progress=i / steps)
        r.result = {"steps": steps}


@app.function(image=blender, secrets=[AWS, ANTHROPIC, OPENAI, CLAUDE_OAUTH], cpu=2.0, memory=4096, timeout=3600,
              env={"DOLLY_REMOTE_RENDER": "1"})
def agent_job(job_id: str, kind: str, target: str, inputs: dict, spec: dict, instructions: str,
              style_guide: str = "", provider: dict | None = None, control: str = "scripts"):
    from dolly_core.config import store_from_env
    from dolly_worker.agent import run_agent_job
    from dolly_worker.events import job
    with job(job_id, kind=kind, target=target) as r:
        r.result = run_agent_job(reporter=r, store=store_from_env(), kind=kind, target=target, inputs=inputs,
                                 spec=spec, instructions=instructions, style_guide=style_guide, provider=provider,
                                 control=control)


@app.function(image=blender, secrets=[AWS], gpu="L4", timeout=900, scaledown_window=600)
def render_png(target: str, inputs: dict, view: str = "three_quarter", engine: str = "EEVEE", width: int = 640,
               height: int = 800, frame: int | None = None, camera: str | None = None) -> str:
    """Render one preview of ``target`` (with its linked inputs) on the GPU; returns the PNG's blob hash."""
    import tempfile
    from pathlib import Path
    from dolly_core.config import store_from_env
    from dolly_worker.blender import Workspace
    store = store_from_env()
    with tempfile.TemporaryDirectory() as td:
        store.materialize(inputs, Path(td))
        ws = Workspace(Path(td), target)
        try:
            return store.put_file(ws.preview("render", view=view, engine=engine, size=(width, height), frame=frame,
                                             camera=camera))[0]
        finally:
            ws.cleanup()


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=2400, env={"DOLLY_REMOTE_RENDER": "1"})
def derive_scene(job_id: str, target: str, inputs: dict, source: str, voices: dict | None = None):
    """Scene sheet + Draft GLB (CPU, ~1 min and ~2.5 GB for sh010) and a thumbnail through the scene camera (GPU)."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.scene import run_scene_job
    with job(job_id, target=target) as r:
        r.result = run_scene_job(reporter=r, store=store_from_env(), target=target, inputs=inputs, source=source,
                                 voices=voices)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=2400, env={"DOLLY_REMOTE_RENDER": "1"})
def apply_scene(job_id: str, target: str, inputs: dict, edits: list, base_sheet: str, voices: dict | None = None):
    """Apply Scene-workspace edits and re-prepare the scene (sheet, Draft, thumbnail); Django commits the revision."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.scene import run_apply_job
    with job(job_id, target=target) as r:
        r.result = run_apply_job(reporter=r, store=store_from_env(), target=target, inputs=inputs, edits=edits,
                                 base_sheet=base_sheet, voices=voices)


@app.function(image=blender, secrets=[AWS], gpu=["L4", "A10G", "L40S"], timeout=3600)
def change_motion(job_id: str, target: str, inputs: dict, old: str, new: str, tests: dict | None = None):
    """Before/after videos of a proposed change to an animated file (EEVEE on the GPU); ``tests`` ({key: action}):
    motion tests in the new version, each filmed too."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.motion import run_change_motion
    with job(job_id, target=target) as r:
        r.result = run_change_motion(reporter=r, store=store_from_env(), target=target, inputs=inputs, old=old, new=new,
                                     tests=tests)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=2400, env={"DOLLY_REMOTE_RENDER": "1"})
def perf_eyes(job_id: str, target: str, inputs: dict, character: str = "", character_name: str = ""):
    """Blinks and eye movement on a character (in a shot, or its own file), layered over its face; a change to review."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.motion import run_eyes
    with job(job_id, target=target) as r:
        r.result = run_eyes(reporter=r, store=store_from_env(), target=target, inputs=inputs, character=character,
                            character_name=character_name)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=2400, env={"DOLLY_REMOTE_RENDER": "1"})
def motion_tests(job_id: str, target: str, inputs: dict):
    """A turn in place and a talk on a base model or a character, next to its walk; the result is a change to review."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.motion import run_motion_tests
    with job(job_id, target=target) as r:
        r.result = run_motion_tests(reporter=r, store=store_from_env(), target=target, inputs=inputs)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=2400, env={"DOLLY_REMOTE_RENDER": "1"})
def contact_ease(job_id: str, target: str, inputs: dict):
    """The walk's knees eased through each heel strike on a base model or a character; a change to review."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.motion import run_contact_ease
    with job(job_id, target=target) as r:
        r.result = run_contact_ease(reporter=r, store=store_from_env(), target=target, inputs=inputs)


@app.function(image=blender, secrets=[AWS], gpu="L4", timeout=900, scaledown_window=600)
def look_frame(job_id: str, target: str, inputs: dict, edits: list, base_sheet: str, camera: str, frame: int):
    """The Look view: an EEVEE frame at the playhead through a camera, with pending edits on a throwaway copy."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.scene import run_look
    with job(job_id, target=target) as r:
        r.heartbeat("Rendering the Look frame", progress=0.3)
        r.result = run_look(store=store_from_env(), target=target, inputs=inputs, edits=edits, base_sheet=base_sheet,
                            camera=camera, frame=frame)


@app.function(image=blender, secrets=[AWS], cpu=2.0, memory=4096, timeout=900)
def character_from_base(job_id: str, base: str, inputs: dict, target: str, name: str):
    """Create from base: copy a style base model into characters/<slug>/ in Dolly's character-file convention."""
    from dolly_core.config import store_from_env
    from dolly_worker.character import run_from_base
    from dolly_worker.events import job
    with job(job_id, target=target) as r:
        r.result = run_from_base(reporter=r, store=store_from_env(), base=base, inputs=inputs, target=target, name=name)


@app.function(image=blender, secrets=[AWS], gpu="L4", timeout=1800)
def derive_preview(job_id: str, target: str, inputs: dict, kind: str):
    from dolly_core.config import store_from_env
    from dolly_worker.agent import run_derive_job
    from dolly_worker.events import job
    with job(job_id, target=target) as r:
        r.result = run_derive_job(reporter=r, store=store_from_env(), target=target, inputs=inputs, kind=kind)


@app.function(image=blender, secrets=[AWS, ANTHROPIC, CLAUDE_OAUTH], timeout=900)
def shot_breakdown(job_id: str, heading: str, elements: list, cast: list):
    """Claude reads the writer's cuts in one script scene (ranges of its lines); Django saves it as a proposal."""
    from dolly_core.shots import propose_with_claude
    from dolly_worker.claude_cli import ask_json
    from dolly_worker.events import job
    with job(job_id, target=heading) as r:
        r.heartbeat("Claude is reading the scene", progress=0.2)
        shots = propose_with_claude(heading, elements, cast, lambda prompt, schema: ask_json(prompt, schema)[0])
        r.result = {"shots": shots, "count": len(shots)}


# ---------- performance: dialogue audio, lip sync, face takes, body reference ----------
@app.function(image=text, secrets=[AWS, OPENAI], timeout=900)
def perf_transcribe(job_id: str, audio: str, inputs: dict, lines: list):
    """Whisper word timings for a shot's dialogue audio, lined up with its script lines."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.performance import run_transcribe
    with job(job_id, target=audio) as r:
        r.result = run_transcribe(reporter=r, store=store_from_env(), audio=audio, inputs=inputs, lines=lines)


@app.function(image=blender, secrets=[AWS], cpu=2.0, memory=4096, timeout=1800)
def perf_prepare(job_id: str, video: str, inputs: dict, audio: bool = True):
    """A browser-playable copy of an uploaded take and its audio as WAV."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.performance import run_prepare_video
    with job(job_id, target=video) as r:
        r.result = run_prepare_video(reporter=r, store=store_from_env(), video=video, inputs=inputs, audio=audio)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=2400, env={"DOLLY_REMOTE_RENDER": "1"})
def perf_apply(job_id: str, **kw):
    """Lip sync or a face take onto a character in a shot; the result is a change to review."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.performance import run_apply
    with job(job_id, target=kw.get("target", "")) as r:
        r.result = run_apply(reporter=r, store=store_from_env(), **kw)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=1800, env={"DOLLY_REMOTE_RENDER": "1"})
def shot_camera(job_id: str, target: str, inputs: dict, mark: dict, resolution: list | None = None, frame: int = 0):
    """A camera set-up from the script's shot mark onto a shot file's camera; the result is a change to review."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.shot import run_shot_camera
    with job(job_id, target=target) as r:
        r.result = run_shot_camera(reporter=r, store=store_from_env(), target=target, inputs=inputs, mark=mark,
                                   resolution=tuple(resolution or (1920, 804)), frame=frame)


@app.function(image=blender, secrets=[AWS], cpu=2.0, memory=4096, timeout=1800)
def perf_retarget(job_id: str, capture: str, inputs: dict, fps: float, rig: dict, options: dict | None = None,
                  blend: str = "", character: str = ""):
    """Make keyframes: a body capture -> the rig controls' values per frame (keys.json). ``options``: the filmmaker's
    tuning (trim, smoothing, foot_lock, hands_off_body, toes_clear; dolly_core.retarget.tuning). ``blend`` and ``character``: the
    shot file and the character's collection, whose mesh Blender measures (CPU) to keep the hands off the body."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.performance import run_retarget
    with job(job_id, target=capture) as r:
        r.result = run_retarget(reporter=r, store=store_from_env(), capture=capture, inputs=inputs, fps=fps, rig=rig,
                                options=options, blend=blend, character=character)


@app.function(image=vision, secrets=[AWS], cpu=4.0, memory=8192, timeout=3600)
def perf_capture(job_id: str, video: str, inputs: dict):
    """Body and face landmarks from a reference video, plus a skeleton overlay to watch in Dolly."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.performance import run_capture
    with job(job_id, target=video) as r:
        r.result = run_capture(reporter=r, store=store_from_env(), video=video, inputs=inputs, models="/opt/models")


# ---------- rendering (EEVEE on GPUs, in chunks) ----------
@app.function(image=blender, secrets=[AWS], gpu=["L4", "A10G", "L40S"], timeout=3600, max_containers=8)
def render_frames(target: str, inputs: dict, first: int, last: int, quality: str, step: int = 1) -> dict:
    """One contiguous chunk of a shot's frames (one shader compile per container); step 2 = every other frame."""
    from dolly_core.config import store_from_env
    from dolly_worker.render import run_chunk
    return run_chunk(store=store_from_env(), target=target, inputs=inputs, first=first, last=last, quality=quality, step=step)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=7200)
def render_shot(job_id: str, target: str, inputs: dict, first: int, last: int, fps: float, quality: str, on_twos: bool = False):
    """Render a shot: chunks in parallel on GPUs, then the audio mixdown, an MP4 for Dolly and a ProRes .mov for Resolve.
    on_twos (Style / the Render checkbox): every other frame rendered and held for two (see run_shot)."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.render import run_shot
    with job(job_id, target=target) as r:
        def chunks(spans, step=1):
            return render_frames.starmap([(target, inputs, a, b, quality, step) for a, b in spans], order_outputs=False)
        r.result = run_shot(reporter=r, store=store_from_env(), target=target, inputs=inputs, first=first, last=last,
                            fps=fps, quality=quality, render_chunks=chunks, on_twos=on_twos)


# ---------- character review: renders (GPU) and the AI reviewer ----------
@app.function(image=blender, secrets=[AWS], gpu=["L4", "A10G", "L40S"], timeout=7200)
def review_render(job_id: str, target: str, inputs: dict, turntable_frames: int = 72, walk_frames: int = 120):
    """Turntable, expressions, walk and talk renders of a base model or a character, in one container."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.review import run_review_renders
    with job(job_id, target=target) as r:
        r.result = run_review_renders(reporter=r, store=store_from_env(), target=target, inputs=inputs,
                                      turntable_frames=turntable_frames, walk_frames=walk_frames)


@app.function(image=blender, secrets=[AWS], gpu=["L4", "A10G", "L40S"], timeout=7200)
def rounds_renders(target: str, inputs: dict) -> dict:
    """One fix round's review renders (character_rounds calls this; no job of its own)."""
    from dolly_core.config import store_from_env
    from dolly_worker.review import run_review_renders

    class Quiet:
        def emit(self, *a, **k): pass
        def heartbeat(self, *a, **k): pass
        def inbox(self): return []
    return run_review_renders(reporter=Quiet(), store=store_from_env(), target=target, inputs=inputs)


@app.function(image=blender, secrets=[AWS, ANTHROPIC, OPENAI, CLAUDE_OAUTH], cpu=2.0, memory=4096, timeout=24 * 3600,
              env={"DOLLY_REMOTE_RENDER": "1"})
def character_rounds(job_id: str, target: str, inputs: dict, start_review: dict, focus: list, cap: dict, kind_label: str,
                     spec: dict, style_guide: str = "", provider: dict | None = None, refs: list | None = None, name: str = "",
                     control: str = "scripts", old: str | None = None):
    """Fix rounds overnight: fix agent -> review renders (rounds_renders, GPU) -> AI review -> the next round, until
    the reviewer says it reads as human, the focus scores stop improving, or a cap. Each round is a proposal."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.rounds import run_rounds
    with job(job_id, target=target) as r:
        r.result = run_rounds(reporter=r, store=store_from_env(), target=target, inputs=inputs, start_review=start_review,
                              focus=focus, cap=cap, kind_label=kind_label, spec=spec, style_guide=style_guide,
                              provider=provider, refs=refs, name=name, control=control, old=old,
                              renders=lambda t, ins, beat: _wait(rounds_renders.spawn(t, ins), beat, r))


def _wait(call, beat, reporter, every: int = 60):
    """A spawned call's result, with a heartbeat (and a cancel check) every minute while it runs."""
    try:
        while True:
            try:
                return call.get(timeout=every)
            except TimeoutError:
                reporter.inbox()                              # raises Cancelled when asked to stop
                beat()
    except BaseException:
        call.cancel()                                         # don't leave a GPU rendering for nobody
        raise


@app.function(image=blender, secrets=[AWS, ANTHROPIC, CLAUDE_OAUTH], timeout=1800)
def review_ai(job_id: str, images: dict, refs: list, name: str, notes: str = "", motion: dict | None = None,
              frames: dict | None = None):
    """Claude reviews the renders against the references and the vision's "reads as human" bar, with the motion
    check's numbers (motion) and each still's frame (frames)."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.review import run_ai_review
    with job(job_id, target=name) as r:
        r.heartbeat("Claude is reviewing the renders", progress=0.3)
        r.result = run_ai_review(store=store_from_env(), images=images, refs=refs, name=name, notes=notes,
                                 motion=motion, frames=frames)
