"""Computer use: one live Blender session that both scripts and on-screen actions act on.

- LiveSession: starts Blender (GUI on a virtual X display, or background for tests) with the Dolly live-session add-on,
  and runs Python inside that session over a local socket.
- Computer: screenshot / mouse / keyboard on the virtual display (ImageMagick `import`, `xdotool`).
- LiveWorkspace: the Workspace interface (inspect, set_material_input, run_bpy, preview) routed through the live
  session, so the GUI always shows the current state and nothing is overwritten by a second Blender process.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .blender import BLENDER, SCRIPTS, Workspace, _env, run

SCREEN = (1600, 1000)            # fits model image limits without rescaling


def _free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    return port


class LiveSession:
    def __init__(self, blend: Path, gui: bool, display: str = ":99", timeout: float = 180):
        self.blend, self.gui, self.display = Path(blend), gui, display
        self.port = _free_port()
        self.xvfb = None
        env = _env()
        if gui:
            self._start_display()
            env["DISPLAY"] = display
            env["BLENDER_USER_CONFIG"] = self._quiet_config()
            # default preferences, saved with the splash off, so no first-run "Quick Setup" covers the screen
            args = [BLENDER, "--gpu-backend", "opengl", "-p", "0", "0", str(SCREEN[0]), str(SCREEN[1]), str(self.blend)]
        else:
            args = [BLENDER, "--factory-startup", "-b", str(self.blend)]
        args += ["--python", str(SCRIPTS / "live_session.py"), "--", str(self.port)]
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        self.log: list[str] = []
        ready = threading.Event()

        def pump():
            for line in self.proc.stdout:
                self.log.append(line.rstrip()); self.log = self.log[-400:]
                if "DOLLY_LIVE_READY" in line:
                    ready.set()

        threading.Thread(target=pump, daemon=True).start()
        if not ready.wait(timeout):
            self.close()
            raise RuntimeError("Blender live session didn't start:\n" + "\n".join(self.log[-40:]))
        self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=600)
        self.file = self.sock.makefile("rwb")

    def _quiet_config(self) -> str:
        cfg = tempfile.mkdtemp(prefix="dolly-blender-config-")
        subprocess.run([BLENDER, "-b", "--factory-startup", "--python-expr",
                        "import bpy; p = bpy.context.preferences; p.view.show_splash = False; "
                        "p.view.show_developer_ui = False; bpy.ops.wm.save_userpref()"],
                       env=dict(_env(), BLENDER_USER_CONFIG=cfg), capture_output=True, timeout=120)
        return cfg

    def _start_display(self):
        num = self.display.lstrip(":")
        self.xvfb = subprocess.Popen(["Xvfb", self.display, "-screen", "0", f"{SCREEN[0]}x{SCREEN[1]}x24", "-nolisten", "tcp"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if Path(f"/tmp/.X11-unix/X{num}").exists():
                return
            time.sleep(0.1)
        raise RuntimeError("virtual display (Xvfb) didn't start")

    def call(self, code: str) -> dict:
        self.file.write((json.dumps({"code": code}) + "\n").encode()); self.file.flush()
        line = self.file.readline()
        if not line:
            raise RuntimeError("Blender live session closed:\n" + "\n".join(self.log[-40:]))
        return json.loads(line)

    def close(self):
        try:
            if getattr(self, "file", None):
                self.file.write(b'{"code": "__quit__"}\n'); self.file.flush()
                self.proc.wait(timeout=20)
        except Exception:
            pass
        for p in (self.proc if hasattr(self, "proc") else None, self.xvfb):
            if p and p.poll() is None:
                p.kill()


class Computer:
    """Screen, mouse and keyboard on the virtual display. Coordinates are pixels in the full screenshot."""

    def __init__(self, display: str = ":99"):
        self.env = dict(_env(), DISPLAY=display)

    def _xdo(self, *args):
        subprocess.run(["xdotool", *map(str, args)], env=self.env, check=True, capture_output=True, timeout=30)

    def screenshot(self) -> bytes:
        return subprocess.run(["import", "-window", "root", "png:-"], env=self.env, check=True,
                              capture_output=True, timeout=30).stdout

    def click(self, x: int, y: int, button: str = "left", double: bool = False):
        b = {"left": 1, "middle": 2, "right": 3}[button]
        self._xdo("mousemove", x, y, "click", *(["--repeat", 2] if double else []), b)

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left"):
        b = {"left": 1, "middle": 2, "right": 3}[button]
        self._xdo("mousemove", x1, y1, "mousedown", b, "mousemove", "--sync", x2, y2, "mouseup", b)

    def scroll(self, x: int, y: int, direction: str = "down", amount: int = 3):
        self._xdo("mousemove", x, y, "click", "--repeat", max(1, min(amount, 20)), 5 if direction == "down" else 4)

    def type_text(self, text: str):
        self._xdo("type", "--delay", 15, text)

    def key(self, combo: str):
        self._xdo("key", combo)


FINGERPRINT = (SCRIPTS / "fingerprint.py").read_text()      # the same definition background scripts use


VIEWPORT_SOLID = """
for win in bpy.context.window_manager.windows:
    for area in win.screen.areas:
        if area.type == "VIEW_3D":
            for space in area.spaces:
                if space.type == "VIEW_3D":
                    space.shading.type = "SOLID"
                    space.shading.color_type = "MATERIAL"
"""


REDRAW = """
for _w in bpy.context.window_manager.windows:
    with bpy.context.temp_override(window=_w, screen=_w.screen):
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=1)
"""


class LiveWorkspace(Workspace):
    """Workspace whose edits happen inside a live Blender session (GUI when ``gui``), saved to the file after each."""

    def __init__(self, root: Path, target: str, gui: bool = True, remote_render=None, display: str = ":99"):
        super().__init__(root, target, remote_render=remote_render)
        self.session = LiveSession(self.blend, gui=gui, display=display)
        self.computer = Computer(display) if gui else None
        r = self.session.call(FINGERPRINT + "\n_dolly_mark = _dolly_fingerprint()")
        if not r["ok"]:
            raise RuntimeError(r.get("error"))
        if gui:
            # software OpenGL can't keep up with EEVEE Material Preview; Solid draws fine. Look checks go through
            # render_preview (EEVEE on the GPU) instead.
            self.session.call(VIEWPORT_SOLID)

    def save(self) -> str:
        r = self.session.call("bpy.ops.wm.save_mainfile(compress=True)")
        return "Saved." if r["ok"] else f"Save failed: {r.get('error', '')[-500:]}"

    def inspect(self) -> dict:
        out = self.scratch / "inspect.json"
        r = self.session.call(f"import sys\n_argv = sys.argv\nsys.argv = ['blender', '--', {str(out)!r}]\n"
                              f"try:\n    exec(open({str(SCRIPTS / 'inspect_blend.py')!r}).read(), {{'bpy': bpy, '__name__': '__inspect__'}})\n"
                              f"finally:\n    sys.argv = _argv")
        if not r["ok"]:
            raise RuntimeError(r.get("error"))
        return json.loads(out.read_text())

    def run_bpy(self, code: str, why: str) -> str:
        r = self.session.call("_dolly_before = _dolly_fingerprint()")
        user = self.session.call(code)
        if not user["ok"]:
            return f"The script failed and nothing was saved:\n{user.get('error', '')[-1500:]}\nOutput:\n{user.get('output', '')[-500:]}"
        r = self.session.call("_a = _dolly_fingerprint(); result = {'changed': sorted(k for k in _a if k in _dolly_before and _dolly_before[k] != _a[k]),"
                              " 'added': sorted(k for k in _a if k not in _dolly_before), 'removed': sorted(k for k in _dolly_before if k not in _a)}")
        res = r["result"]
        self.save()
        self.session.call("_dolly_mark = _dolly_fingerprint()")          # script changes are logged here, not again as GUI changes
        self.log.append({"why": why, **{k: v[:60] for k, v in res.items()}})
        summary = (f"Saved. Changed: {', '.join(res['changed']) or 'nothing'}"
                   + (f"; added: {', '.join(res['added'])}" if res["added"] else "")
                   + (f"; removed: {', '.join(res['removed'])}" if res["removed"] else ""))
        printed = (user.get("output") or "").strip()[-1500:]
        return summary + (f"\nScript output:\n{printed}" if printed else "")

    def screenshot(self) -> bytes:
        """What Blender shows now. On a virtual screen with no window manager Blender doesn't repaint by itself, so
        force a redraw first (otherwise screenshots lag behind the real state)."""
        self.session.call(REDRAW)
        return self.computer.screenshot()

    def note_gui_change(self, why: str) -> list[str]:
        """After on-screen edits: save, and record which datablocks changed since the last check (for the review)."""
        r = self.session.call("_a = _dolly_fingerprint()\n"
                              "result = sorted(k for k in _a if _dolly_mark.get(k) != _a[k])\n"
                              "_dolly_mark = _a")
        changed = r.get("result") or []
        if changed:
            self.save()
            self.log.append({"why": why, "changed": changed[:60], "added": [], "removed": []})
        return changed

    def preview(self, name: str, view: str = "three_quarter", engine: str = "EEVEE", size=(640, 800),
                frame: int | None = None, camera: str | None = None) -> Path:
        # a copy of the live state saved NEXT TO the file, so relative library links still resolve (here and remotely)
        copy = self.blend.with_name(f".dolly_preview_{name}.blend")
        r = self.session.call(f"bpy.ops.wm.save_as_mainfile(filepath={str(copy)!r}, copy=True, compress=True)")
        if not r["ok"]:
            raise RuntimeError(r.get("error"))
        out = self.scratch / f"{name}.png"
        try:
            if self.remote_render is not None:
                out.write_bytes(self.remote_render(copy, view, engine, size, frame, camera))
            else:
                run(copy, SCRIPTS / "render_preview.py", str(out), view, engine, str(size[0]), str(size[1]),
                    str(frame) if frame is not None else "-", camera or "-")
        finally:
            copy.unlink(missing_ok=True)
        return out

    def cleanup(self):
        try:
            self.save()
        finally:
            self.session.close()
            super().cleanup()
