"""Dolly's Modal workers. Deploy from workers/:  ../.venv-dolly/bin/python -m modal deploy app.py

Secrets: dolly-dev-aws (S3 + SQS, scoped IAM user) and dolly-anthropic (ANTHROPIC_API_KEY, for agent jobs).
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
    .pip_install("boto3==1.35.99", "click==8.1.8", "anthropic==2.22.0", "pydantic==2.10.4")   # @beta_tool needs pydantic v2
    .add_local_python_source("dolly_worker", "dolly_core")
)

AWS = modal.Secret.from_name("dolly-dev-aws")
ANTHROPIC = modal.Secret.from_name("dolly-anthropic")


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


@app.function(image=blender, secrets=[AWS, ANTHROPIC], gpu="L4", timeout=3600)
def agent_job(job_id: str, kind: str, target: str, inputs: dict, spec: dict, instructions: str,
              style_guide: str = "", provider: dict | None = None):
    from dolly_core.config import store_from_env
    from dolly_worker.agent import run_agent_job
    from dolly_worker.events import job
    with job(job_id, kind=kind, target=target) as r:
        r.result = run_agent_job(reporter=r, store=store_from_env(), kind=kind, target=target, inputs=inputs,
                                 spec=spec, instructions=instructions, style_guide=style_guide, provider=provider)


@app.function(image=blender, secrets=[AWS], gpu="L4", timeout=1800)
def derive_preview(job_id: str, target: str, inputs: dict, kind: str):
    from dolly_core.config import store_from_env
    from dolly_worker.agent import run_derive_job
    from dolly_worker.events import job
    with job(job_id, target=target) as r:
        r.result = run_derive_job(reporter=r, store=store_from_env(), target=target, inputs=inputs, kind=kind)
