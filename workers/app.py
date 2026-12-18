"""Dolly's Modal workers. Deploy from workers/:  ../.venv-dolly/bin/python -m modal deploy app.py

Secrets: dolly-dev-aws (S3 + SQS, scoped IAM user), dolly-anthropic (ANTHROPIC_API_KEY: Claude and Claude Code agents)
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
    .add_local_python_source("dolly_worker", "dolly_core")
)

# script features (shot breakdowns, script doctor): the Anthropic API, no Blender. Allowed: they don't touch Blender.
text = (modal.Image.debian_slim(python_version="3.12").pip_install("boto3==1.35.99", "anthropic==2.22.0")
        .add_local_python_source("dolly_worker", "dolly_core"))

AWS = modal.Secret.from_name("dolly-dev-aws")
ANTHROPIC = modal.Secret.from_name("dolly-anthropic")
OPENAI = modal.Secret.from_name("dolly-openai")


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


@app.function(image=blender, secrets=[AWS, ANTHROPIC, OPENAI], cpu=2.0, memory=4096, timeout=3600,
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
def derive_scene(job_id: str, target: str, inputs: dict, source: str):
    """Scene sheet + Draft GLB (CPU, ~1 min and ~2.5 GB for sh010) and a thumbnail through the scene camera (GPU)."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.scene import run_scene_job
    with job(job_id, target=target) as r:
        r.result = run_scene_job(reporter=r, store=store_from_env(), target=target, inputs=inputs, source=source)


@app.function(image=blender, secrets=[AWS], cpu=4.0, memory=8192, timeout=2400, env={"DOLLY_REMOTE_RENDER": "1"})
def apply_scene(job_id: str, target: str, inputs: dict, edits: list, base_sheet: str):
    """Apply Scene-workspace edits and re-prepare the scene (sheet, Draft, thumbnail); Django commits the revision."""
    from dolly_core.config import store_from_env
    from dolly_worker.events import job
    from dolly_worker.scene import run_apply_job
    with job(job_id, target=target) as r:
        r.result = run_apply_job(reporter=r, store=store_from_env(), target=target, inputs=inputs, edits=edits,
                                 base_sheet=base_sheet)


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


@app.function(image=text, secrets=[AWS, ANTHROPIC], timeout=600)
def shot_breakdown(job_id: str, heading: str, elements: list, cast: list):
    """Claude proposes a shot list for one script scene (ranges of its lines); Django saves it as a proposal."""
    import anthropic

    from dolly_core.shots import propose_with_claude
    from dolly_worker.events import job
    with job(job_id, target=heading) as r:
        r.heartbeat("Claude is reading the scene", progress=0.2)
        shots = propose_with_claude(heading, elements, cast, anthropic.Anthropic())
        r.result = {"shots": shots, "count": len(shots)}
