"""Render a .blend with EEVEE on Modal GPUs (Blender 5.1.1, L4). See SKILL.md.

Animation, split into contiguous frame chunks (one container per chunk):

    .venv313/bin/modal run .claude/skills/modal-render/modal_eevee.py::frames \
        --blend scratch/shot/scene.blend --deps scratch/shot/set.blend \
        --first 1 --last 240 --chunk 30 --out scratch/shot/frames

Stills via your own bpy script (one container per ';'-separated group of args):

    .venv313/bin/modal run .claude/skills/modal-render/modal_eevee.py::script \
        --blend projects/poc_mystery_remake/assets/characters/viktor.blend \
        --script /path/to/harness.py --groups "rest,arms_up;squat,sit" --out /path/to/out

The script is run as `blender -b <blend> --python <script> -- <outdir> <group>` and must write its
images (any extension) into <outdir>. All paths are relative to the repo root or absolute inside it,
except --script and --out, which may be anywhere. Every uploaded file keeps its repo-relative path on
the volume, so relative library links (//../../assets/...) still resolve.
"""
import pathlib
import subprocess
import tempfile

import modal

# Repo root when run locally; inside the container this file sits at /root and REPO is unused.
_here = pathlib.Path(__file__).resolve()
REPO = _here.parents[3] if len(_here.parents) > 3 else _here.parent
app = modal.App("marionette-eevee")
vol = modal.Volume.from_name("marionette-assets", create_if_missing=True)
ROOT = "/assets/repo"
# The account allows 10 GPUs at once, shared by every running app; extra calls queue.
MAX_GPUS = 10
# Fallback order when Modal has no L4 capacity (all run EEVEE through the same EGL path).
GPUS = ["L4", "A10G", "L40S"]

image = (
    modal.Image.from_registry("ubuntu:24.04", add_python="3.12")
    .run_commands("apt-get update")
    .apt_install("wget", "xz-utils", "libegl1", "libgl1", "libglvnd0", "libglx0", "libopengl0",
                 "libglu1-mesa", "ca-certificates", "libsm6", "libxi6", "libxrender1", "libxkbcommon0",
                 "libxxf86vm1", "libxfixes3", "libx11-6", "libgomp1", "libvulkan1")
    .run_commands(
        "wget -q https://download.blender.org/release/Blender5.1/blender-5.1.1-linux-x64.tar.xz -O /tmp/b.tar.xz",
        "tar -xf /tmp/b.tar.xz -C /opt/ && mv /opt/blender-5.1* /opt/blender && rm /tmp/b.tar.xz",
    )
    .env({"NVIDIA_DRIVER_CAPABILITIES": "all", "__EGL_VENDOR_LIBRARY_DIRS": "/usr/share/glvnd/egl_vendor.d"})
    .run_commands(
        "mkdir -p /usr/share/glvnd/egl_vendor.d && "
        "echo '{\"file_format_version\":\"1.0.0\",\"ICD\":{\"library_path\":\"libEGL_nvidia.so.0\"}}' "
        "> /usr/share/glvnd/egl_vendor.d/10_nvidia.json"
    )
)

# GPU calls fail in background mode until a render has created a context, so report the
# renderer from the first render_post. A software fallback shows up as llvmpipe.
PROBE = """
import bpy
def _marionette_gpu_probe(*_):
    if getattr(bpy, "_marionette_probed", False):
        return
    bpy._marionette_probed = True
    try:
        import gpu
        print("GL_RENDERER", gpu.platform.renderer_get(), gpu.platform.backend_type_get(), flush=True)
    except Exception as e:
        print("GL_RENDERER probe failed:", e, flush=True)
bpy.app.handlers.render_post.append(_marionette_gpu_probe)
"""


def _run(cmd, outdir):
    p = subprocess.run(cmd, capture_output=True, text=True)
    files = {f.name: f.read_bytes() for f in pathlib.Path(outdir).iterdir() if f.is_file()}
    out = p.stdout + p.stderr
    renderer = next((l for l in out.splitlines() if l.startswith("GL_RENDERER")), "GL_RENDERER unknown")
    return {"files": files, "rc": p.returncode, "renderer": renderer,
            "log": out[-4000:] if p.returncode or not files else ""}


@app.function(image=image, gpu=GPUS, cpu=8.0, memory=16384, timeout=3600, volumes={"/assets": vol}, retries=1,
              max_containers=MAX_GPUS)
def render_frames(blend: str, start: int, end: int, pct: int) -> dict:
    with tempfile.TemporaryDirectory() as d:
        setup = pathlib.Path(d) / "setup.py"
        setup.write_text(PROBE + f"s = bpy.context.scene\ns.render.engine = 'BLENDER_EEVEE'\n"
                         f"s.render.resolution_percentage = {pct}\ns.render.filepath = '{d}/frames/frame_'\n")
        (pathlib.Path(d) / "frames").mkdir()
        r = _run(["/opt/blender/blender", "-b", f"{ROOT}/{blend}", "--python", str(setup),
                  "-s", str(start), "-e", str(end), "-a"], pathlib.Path(d) / "frames")
    return r | {"label": f"{start}-{end}"}


@app.function(image=image, gpu=GPUS, cpu=8.0, memory=16384, timeout=3600, volumes={"/assets": vol}, retries=1,
              max_containers=MAX_GPUS)
def render_script(blend: str, script_src: str, group: str) -> dict:
    with tempfile.TemporaryDirectory() as d:
        script = pathlib.Path(d) / "job_script.py"
        script.write_text(PROBE + "\n" + script_src)
        out = pathlib.Path(d) / "out"
        out.mkdir()
        r = _run(["/opt/blender/blender", "-b", f"{ROOT}/{blend}", "--python", str(script), "--", str(out), group], out)
    return r | {"label": group}


def _rel(path):
    p = pathlib.Path(path)
    p = (p if p.is_absolute() else REPO / p).resolve()
    return p.relative_to(REPO).as_posix()


def _upload(blend, deps):
    files = [_rel(blend)] + [_rel(x) for x in deps.split(",") if x]
    with vol.batch_upload(force=True) as b:
        for f in files:
            b.put_file(str(REPO / f), f"repo/{f}")
    print("uploaded", files, flush=True)
    return files[0]


def _collect(results, out):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for r in results:
        for name, data in r["files"].items():
            (out / name).write_bytes(data)
            total += 1
        print(f"[{r['label']}] {len(r['files'])} files rc={r['rc']} {r['renderer']}", flush=True)
        if r["log"]:
            print(r["log"], flush=True)
    print("TOTAL", total, "->", out)


@app.local_entrypoint()
def frames(blend: str, out: str, first: int = 1, last: int = 1, chunk: int = 30, pct: int = 100, deps: str = ""):
    blend = _upload(blend, deps)
    ranges = [(blend, s, min(s + chunk - 1, last), pct) for s in range(first, last + 1, chunk)]
    _collect(render_frames.starmap(ranges, order_outputs=False), out)


@app.local_entrypoint()
def script(blend: str, script: str, groups: str, out: str, deps: str = ""):
    blend = _upload(blend, deps)
    src = pathlib.Path(script).read_text()
    jobs = [(blend, src, g) for g in groups.split(";") if g]
    _collect(render_script.starmap(jobs, order_outputs=False), out)
