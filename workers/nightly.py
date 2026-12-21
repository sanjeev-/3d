"""Blender and a GPU for the overnight routine (docs/NIGHTLY.md), on Modal, with the real project files.

Separate from the live ``dolly-workers`` app and never deployed: the routine runs it with ``modal run``, which builds
the images from the routine's own checkout, so it tests the code it just wrote. Nothing here reports to Dolly's event
queue, commits a revision or writes project files. Results come back as return values (text, PNG and MP4 bytes).

    modal run workers/nightly.py::files --project poc_mystery_remake          # the current revision's paths
    modal run --detach workers/nightly.py::tests --args "tests/test_motion.py -x"   # the worker tests, real Blender + GPU

In a Claude Code cloud sandbox, first let Modal's client trust the egress gateway, which re-signs TLS (Modal only
trusts certifi):  cat "$SSL_CERT_FILE" >> "$(python -c 'import certifi; print(certifi.where())')"

For a long run, start it and come back for it, so nothing has to stay connected:
    modal run --detach workers/nightly.py::tests_start --args "tests"     # prints CALL_ID fc-...
    modal run workers/nightly.py::tests_result --call-id fc-... --wait 60  # summary + EXIT, or "still running"
(An interrupted `modal run` cancels what it started unless the app is detached.)
    modal run workers/nightly.py::render --project poc_mystery_remake --path style/base/male.blend --view side --frame 13 --out m.png
    modal run workers/nightly.py::script --project poc_mystery_remake --path style/base/male.blend --script my.py --out-dir out/

Each GPU call is a few cents (an L4 is about $0.80/hour); the routine keeps a night's total under its cap.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

import modal

from app import AWS, blender_base, with_code

app = modal.App("dolly-nightly")
# the tests and the repo files they read (the common base models are fetched from the project instead)
image = (with_code(blender_base.pip_install("pytest==8.3.5", "pytest-timeout==2.3.1", "moto[s3]==5.0.28", "pydantic==2.10.6")
                   # Dolly's code (mounted at /root) importable from any subprocess, as the editable install is on the Mac
                   .run_commands("python -c \"import site, pathlib; pathlib.Path(site.getsitepackages()[0], 'dolly_root.pth').write_text('/root\\n')\""))
         .add_local_file("app.py", "/root/app.py")                    # nightly imports its images from app
         .add_local_dir("tests", "/root/workers/tests")
         .add_local_dir("dolly_worker", "/root/workers/dolly_worker", ignore=["__pycache__"]))   # the repo's layout
# Tests that hang in this container but pass on the Mac (2026-12-20). Remove an entry once it's fixed.
#   the MCP stdio round trip: the client never gets the server's initialize reply here
KNOWN_HANGS = ("tests/test_providers.py::test_mcp_server_serves_the_same_tools",)
SKIP = (".mov", ".mp4", ".m4a")                    # mocap reference videos: large, and nothing here needs them


def _manifest(project: str) -> dict:
    from dolly_core.config import store_from_env
    st = store_from_env()
    key = f"{st.prefix}manifests/{project}.json"
    try:
        return json.loads(st.s3.get_object(Bucket=st.bucket, Key=key)["Body"].read())
    except st.s3.exceptions.NoSuchKey:
        raise SystemExit(f"No manifest for {project}: on the Mac, run `manage.py write_manifests`.") from None


def _checkout(project: str, root: Path, videos: bool = False) -> dict:
    """The project's current revision under ``root`` (same relative paths, so library links resolve)."""
    from dolly_core.config import store_from_env
    m = _manifest(project)
    files = {p: h for p, h in m["files"].items() if videos or not p.lower().endswith(SKIP)}
    store_from_env().materialize(files, root)
    return m


def _stage_for_tests(project: str, root: Path, repo: Path) -> None:
    """Put the real files where the worker tests look on the Mac: the staged Dolly import (scratch/dolly_import/),
    the common base models, and Viktor in the old asset layout."""
    staged = repo / "scratch/dolly_import" / project
    staged.parent.mkdir(parents=True, exist_ok=True)
    if not staged.exists():
        staged.symlink_to(root, target_is_directory=True)
    base = repo / "projects/common/assets/characters/base"
    base.mkdir(parents=True, exist_ok=True)
    for t in ("male", "female"):
        if (root / f"style/base/{t}.blend").exists():
            (base / f"base_{t}.blend").write_bytes((root / f"style/base/{t}.blend").read_bytes())
    if (root / "characters/viktor").is_dir():
        old = repo / "projects" / project / "assets/characters"
        old.mkdir(parents=True, exist_ok=True)
        (old / "viktor.blend").write_bytes((root / "characters/viktor/viktor.blend").read_bytes())
        if (root / "characters/viktor/support").is_dir() and not (old / "viktor_support").exists():
            (old / "viktor_support").symlink_to(root / "characters/viktor/support", target_is_directory=True)


@app.function(image=image, secrets=[AWS], timeout=300)
def manifest(project: str) -> dict:
    return _manifest(project)


@app.function(image=image, secrets=[AWS], gpu=["L4", "A10G"], memory=16384, cpu=4.0, timeout=3600)
def run_tests(args: str = "", project: str = "poc_mystery_remake") -> str:
    """pytest in workers/ with real Blender and a GPU. The common base models are fetched from the project to where
    the tests look for them (projects/common/assets/characters/base/)."""
    repo = Path("/root")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _checkout(project, root)
        _stage_for_tests(project, root, repo)
        # streamed to the container log as it runs (and so to `modal run`), and kept for the summary
        # a hung test fails after 15 minutes instead of using the whole hour; KNOWN_HANGS are skipped unless named
        extra = ["--timeout=900"] + [f"--deselect={t}" for t in KNOWN_HANGS if t.split("::")[-1] not in args]
        proc = subprocess.Popen(["python", "-m", "pytest", "-p", "no:cacheprovider", *extra, *(args.split() or ["tests"])],
                                cwd=repo / "workers", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                env=dict(os.environ, PYTHONPATH="/root"))
        lines = []
        for line in proc.stdout:
            print(line, end="", flush=True)
            lines.append(line)
        proc.wait(timeout=3300)
        r = subprocess.CompletedProcess(proc.args, proc.returncode)
    out = "".join(lines)
    tail = out[-16000:] if len(out) > 16000 else out
    summary = "\n".join(l for l in out.splitlines() if l.startswith(("FAILED", "ERROR", "SKIPPED")) or " passed" in l or " failed" in l)
    return tail + "\n---- summary ----\n" + summary + f"\nEXIT {r.returncode}"


@app.function(image=image, secrets=[AWS], gpu=["L4", "A10G"], timeout=1800)
def render_png(project: str, path: str, view: str = "three_quarter", frame: int = 0, width: int = 640, height: int = 800,
               camera: str = "") -> bytes:
    """An EEVEE preview of a project file at its current revision (render_preview.py, as agents see it)."""
    from dolly_worker.blender import Workspace
    with tempfile.TemporaryDirectory() as td:
        _checkout(project, Path(td))
        ws = Workspace(Path(td), path)
        try:
            return ws.preview("night", view=view, size=(width, height), frame=frame or None, camera=camera or None).read_bytes()
        finally:
            ws.cleanup()


@app.function(image=image, secrets=[AWS], gpu=["L4", "A10G"], timeout=3600)
def run_script(project: str, path: str, script: str, args: list[str] | None = None) -> dict:
    """Run a bpy script on a project file at its current revision. The script gets ``-- <out_dir> [args...]``;
    whatever it writes to out_dir comes back (name -> bytes), with its output. Nothing is saved to the project."""
    from dolly_worker.blender import BLENDER
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        _checkout(project, root)
        out, sp = Path(td) / "out", Path(td) / "script.py"
        out.mkdir()
        sp.write_text(script)
        r = subprocess.run([BLENDER, "-b", "--factory-startup", str(root / path), "--python", str(sp), "--", str(out),
                            *(args or [])], capture_output=True, text=True, timeout=3300)
        files = {f.relative_to(out).as_posix(): f.read_bytes() for f in out.rglob("*") if f.is_file()}
        return {"log": (r.stdout + r.stderr)[-20000:], "exit": r.returncode, "files": files}


# ---------- entry points for `modal run` ----------
@app.local_entrypoint()
def files(project: str = "poc_mystery_remake"):
    m = manifest.remote(project)
    print(f"{project} revision {m['revision']}: {len(m['files'])} files")
    for p in sorted(m["files"]):
        print(" ", p)


@app.local_entrypoint()
def tests(args: str = "", project: str = "poc_mystery_remake"):
    out = run_tests.remote(args, project)
    print(out)
    if not out.rstrip().endswith("EXIT 0"):
        raise SystemExit(1)


@app.local_entrypoint()
def tests_start(args: str = "", project: str = "poc_mystery_remake"):
    """Start the tests and return at once with a call id (run with --detach); fetch with ::tests_result."""
    call = run_tests.spawn(args, project)
    print("CALL_ID", call.object_id)


@app.local_entrypoint()
def tests_result(call_id: str, wait: int = 0):
    """The output of a ::tests_start run: its summary and EXIT line, or "still running"."""
    try:
        out = modal.FunctionCall.from_id(call_id).get(timeout=wait)
    except TimeoutError:
        print("still running")
        return
    print(out[out.find("---- summary ----"):] if "---- summary ----" in out else out)
    if not out.rstrip().endswith("EXIT 0"):
        raise SystemExit(1)


@app.local_entrypoint()
def render(project: str, path: str, out: str, view: str = "three_quarter", frame: int = 0, width: int = 640,
           height: int = 800, camera: str = ""):
    Path(out).write_bytes(render_png.remote(project, path, view, frame, width, height, camera))
    print("wrote", out)


@app.local_entrypoint()
def script(project: str, path: str, script: str, out_dir: str, args: str = ""):
    r = run_script.remote(project, path, Path(script).read_text(), args.split())
    print(r["log"])
    for name, data in r["files"].items():
        dest = Path(out_dir) / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        print("wrote", dest)
    if r["exit"] != 0:
        raise SystemExit(r["exit"])
