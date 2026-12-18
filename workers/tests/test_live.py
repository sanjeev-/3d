"""The live Blender session (computer-use mode), run headless here; the GUI half is exercised on Modal with Xvfb."""
import base64
import os
from pathlib import Path

import pytest

from dolly_worker.agent import make_tools, run_agent_job
from dolly_worker.live import LiveWorkspace

from .test_agent import VIKTOR, LocalStore, Recorder

pytestmark = pytest.mark.skipif(not VIKTOR.exists() or not Path(os.environ["DOLLY_BLENDER"]).exists(),
                                reason="needs the POC project and a local Blender")
TARGET = "characters/viktor/viktor.blend"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def live_ws(tmp_path):
    store = LocalStore(tmp_path / "blobs"); h, _ = store.put_file(VIKTOR)
    root = tmp_path / "root"; store.materialize({TARGET: h}, root)
    return LiveWorkspace(root, TARGET, gui=False)


def test_live_session_edits_inspects_and_saves(tmp_path):
    ws = live_ws(tmp_path)
    try:
        assert any(m["name"] == "Viktor brows" for m in ws.inspect()["materials"])
        out = ws.set_material_input("Viktor brows", "scene light shade", "A", "#b5512a")
        assert "materials:Viktor brows" in out and ws.changed               # saved to disk after the edit
        bad = ws.run_bpy("raise ValueError('nope')", "fail")
        assert "failed and nothing was saved" in bad
        state = ws.run_bpy("print(bpy.data.materials['Viktor brows'].name)", "read only")
        assert "Changed: nothing" in state and "Viktor brows" in state       # same live session, state kept
        png = ws.preview("check", engine="WORKBENCH", size=(160, 200))
        assert png.read_bytes()[:4] == b"\x89PNG"
        assert not list(ws.blend.parent.glob(".dolly_preview_*"))           # the preview copy is cleaned up
    finally:
        ws.cleanup()
    assert ws.session.proc.poll() is not None                              # Blender exited


def test_gui_changes_are_tracked_for_the_review(tmp_path):
    """A screen action that changes data is recorded like a script edit (fake screen; real one on Modal)."""
    ws = live_ws(tmp_path)

    class FakeComputer:
        def __init__(self): self.actions = []
        def screenshot(self): return PNG
        def click(self, *a): self.actions.append(("click", a))
        def drag(self, *a): pass
        def scroll(self, *a): pass
        def type_text(self, t): self.actions.append(("type", t))
        def key(self, k): self.actions.append(("key", k))
    ws.computer = FakeComputer()
    ws.screenshot = lambda: PNG                                           # no display here; the redraw path runs on Modal
    try:
        tools = {t.name: t for t in make_tools(ws, "three_quarter")}
        assert {"screenshot", "click", "drag", "scroll", "type_text", "key", "save_file"} <= set(tools)
        # simulate what a click in the GUI would do to the data, then let the tool notice it
        ws.session.call("bpy.data.materials['Viktor hair strands'].diffuse_color = (0.9, 0.2, 0.1, 1)")
        out = tools["click"].call({"x": 800, "y": 500})
        assert out[0]["text"].startswith("GUI: left click at (800, 500).") and "Viktor hair strands" in out[0]["text"]
        assert out[1]["type"] == "image"
        assert ws.log[-1]["why"].startswith("GUI: left click") and "materials:Viktor hair strands" in ws.log[-1]["changed"]
        quiet = tools["key"].call({"combo": "Escape"})                      # nothing changed: nothing logged
        assert "Changed" not in quiet[0]["text"] and len(ws.log) == 1
        assert tools["save_file"].call({}) == "Saved."
    finally:
        ws.cleanup()


def test_agent_job_in_computer_use_mode(tmp_path):
    store = LocalStore(tmp_path / "blobs"); h, _ = store.put_file(VIKTOR)
    steps = [("inspect_file", {}),
             ("set_material_input", {"material": "Viktor brows", "node": "scene light shade", "input": "A", "value": "#b5512a"})]
    out = run_agent_job(reporter=Recorder(), store=store, kind="character", target=TARGET, inputs={TARGET: h}, spec={},
                        instructions="auburn brows", control="computer_use", gui=False,
                        provider={"kind": "scripted", "steps": steps, "summary": "Done via the live session."})
    assert out["changed"] and out["control"] == "computer_use"


def test_unknown_control_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        run_agent_job(reporter=Recorder(), store=None, kind="character", target=TARGET, inputs={}, spec={},
                      instructions="x", control="telepathy")
