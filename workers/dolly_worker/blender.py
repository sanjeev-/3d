"""A working copy of one .blend and the operations agents (and derive jobs) run on it, each in a fresh headless
Blender process.

Scripts run with a stripped environment (no AWS or Anthropic credentials), so an agent-written bpy script can't read
the worker's secrets.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

import dolly_core

SCRIPTS = Path(dolly_core.__file__).parent / "blender"
BLENDER = os.environ.get("DOLLY_BLENDER", "blender")
SAFE_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "NVIDIA_DRIVER_CAPABILITIES", "__EGL_VENDOR_LIBRARY_DIRS",
                 "LD_LIBRARY_PATH")


class BlenderError(RuntimeError):
    pass


def _env() -> dict:
    return {k: os.environ[k] for k in SAFE_ENV_KEYS if k in os.environ}


def file_hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def run(blend: Path, script: Path, *args: str, timeout: int = 600) -> str:
    r = subprocess.run([BLENDER, "-b", "--factory-startup", str(blend), "--python", str(script), "--", *args],
                       capture_output=True, text=True, timeout=timeout, env=_env())
    out = r.stdout + r.stderr
    if r.returncode != 0 or "Traceback" in out and "DOLLY_" not in out:
        raise BlenderError(out[-3000:])
    return out


def run_empty(script: Path, *args: str, timeout: int = 600) -> str:
    """Run a script in Blender with no file open (e.g. to create a new .blend)."""
    r = subprocess.run([BLENDER, "-b", "--factory-startup", "--python", str(script), "--", *args],
                       capture_output=True, text=True, timeout=timeout, env=_env())
    out = r.stdout + r.stderr
    if r.returncode != 0 or "Traceback" in out:
        raise BlenderError(out[-3000:])
    return out


class Workspace:
    """``root`` holds the materialised project files; ``target`` is the .blend being worked on (relative path)."""

    def __init__(self, root: Path, target: str, remote_render=None):
        """``remote_render(blend_path, view, engine, (w, h)) -> png bytes`` renders on another machine (a GPU) when
        this process has none; otherwise previews render here."""
        self.root, self.target = Path(root), target
        self.remote_render = remote_render
        self.blend = self.root / target
        if not self.blend.exists():
            raise FileNotFoundError(self.blend)
        self.original_hash = file_hash(self.blend)
        self.scratch = Path(tempfile.mkdtemp(prefix="dolly-ws-"))
        self.log: list[dict] = []          # every change made, for the proposal summary

    @property
    def changed(self) -> bool:
        return file_hash(self.blend) != self.original_hash

    def inspect(self) -> dict:
        out = self.scratch / "inspect.json"
        run(self.blend, SCRIPTS / "inspect_blend.py", str(out))
        return json.loads(out.read_text())

    def preview(self, name: str, view: str = "three_quarter", engine: str = "EEVEE", size=(640, 800),
                frame: int | None = None, camera: str | None = None) -> Path:
        out = self.scratch / f"{name}.png"
        if self.remote_render is not None:
            out.write_bytes(self.remote_render(self.blend, view, engine, size, frame, camera))
            return out
        run(self.blend, SCRIPTS / "render_preview.py", str(out), view, engine, str(size[0]), str(size[1]),
            str(frame) if frame is not None else "-", camera or "-")
        if not out.exists():
            raise BlenderError(f"preview {name} was not written")
        return out

    def set_material_input(self, material: str, node: str, input: str, value) -> str:
        code = f"""
import bpy
m = bpy.data.materials.get({material!r})
assert m and m.node_tree, "no material named " + {material!r}
n = m.node_tree.nodes.get({node!r})
assert n, "material " + {material!r} + " has no node named " + {node!r}
i = n.inputs.get({input!r})
assert i is not None, "node " + {node!r} + " has no input " + {input!r}
assert not i.is_linked, "that input is driven by another node; change the node feeding it instead"
v = {value!r}
if isinstance(v, str) and v.startswith("#"):
    rgb = [int(v[k:k + 2], 16) / 255 for k in (1, 3, 5)]
    i.default_value = [c ** 2.2 for c in rgb] + [1.0]     # display sRGB -> linear
else:
    i.default_value = v
print("set", m.name, n.name, i.name)
"""
        result = self.run_bpy(code, f"set {material} / {node} / {input} = {value}")
        return result

    def run_bpy(self, code: str, why: str) -> str:
        """Run a bpy script on the working copy and save it. Reports which datablocks changed."""
        script = self.scratch / "agent_script.py"
        fingerprint_src = (SCRIPTS / "fingerprint.py").read_text()
        wrapper = f'''
import bpy, json, sys
sys.path.insert(0, {str(SCRIPTS)!r})          # agent scripts may `import shot_tools`
{fingerprint_src}
fingerprint = _dolly_fingerprint
before = fingerprint()
ns = {{"bpy": bpy, "__name__": "__agent__"}}
try:
    exec(compile(open({str(script) + ".user"!r}).read(), "agent_script", "exec"), ns)
except Exception as e:
    import traceback; print("AGENT_SCRIPT_ERROR", traceback.format_exc()[-2000:]); sys.exit(3)
after = fingerprint()
changed = sorted(k for k in after if before.get(k) != after[k])
added = sorted(k for k in after if k not in before)
removed = sorted(k for k in before if k not in after)
bpy.ops.wm.save_mainfile(compress=True)
print("DOLLY_SCRIPT_RESULT " + json.dumps({{"changed": [c for c in changed if c not in added][:60], "added": added[:60], "removed": removed[:60]}}))
'''
        Path(str(script) + ".user").write_text(code)
        script.write_text(wrapper)
        r = subprocess.run([BLENDER, "-b", "--factory-startup", str(self.blend), "--python", str(script)],
                           capture_output=True, text=True, timeout=600, env=_env())
        out = r.stdout + r.stderr
        if "AGENT_SCRIPT_ERROR" in out:
            err = out.split("AGENT_SCRIPT_ERROR", 1)[1].strip()
            return f"The script failed and nothing was saved:\n{err[-1500:]}"
        line = next((l for l in out.splitlines() if l.startswith("DOLLY_SCRIPT_RESULT ")), None)
        if not line:
            raise BlenderError(out[-3000:])
        res = json.loads(line.split(" ", 1)[1])
        printed = "\n".join(l for l in r.stdout.splitlines()
                            if not l.startswith(("DOLLY_", "Blender ", "Read blend", "Info:", "ℹ")) and l.strip())[-1500:]
        self.log.append({"why": why, **res})
        summary = (f"Saved. Changed: {', '.join(res['changed']) or 'nothing'}"
                   + (f"; added: {', '.join(res['added'])}" if res["added"] else "")
                   + (f"; removed: {', '.join(res['removed'])}" if res["removed"] else ""))
        return summary + (f"\nScript output:\n{printed}" if printed else "")

    def cleanup(self):
        shutil.rmtree(self.scratch, ignore_errors=True)
