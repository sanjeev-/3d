"""Agent and derive jobs. Pure Python + headless Blender; Modal wiring lives in workers/app.py.

An agent job works on a copy of one target .blend. If the file changed, it renders before/after previews, uploads the
new file and previews as blobs, and emits a ``proposal`` event; Django turns that into a changeset for review. Nothing
is committed to the project until you approve it.
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
from pathlib import Path

from .blender import Workspace
from .providers import AgentResult, provider_from

SCOPE = """You change only how characters and environments LOOK: materials, colours, textures, set dressing, set-wide
lighting mood, costume pieces. You never create or move cameras, never change animation, timing, shot composition,
sound or editing; the director does those. Work on the one file you're given; don't touch linked library files."""

SYSTEM = {
    "character": """You are Dolly's character artist, working headlessly in Blender on one character .blend file.
{scope}

How to work:
1. Call inspect_file first to see the objects, collections and materials (with their editable colours).
2. Prefer set_material_input for simple colour or value changes. Use run_bpy for anything else (textures, geometry,
   modifiers); scripts must be idempotent, touch only what the request needs, and print what they changed.
3. Many materials here are texture-driven cel shaders: a colour may come from an image texture rather than a plain
   input. Say so if a request can't be done well with the tools, rather than faking it.
4. Call render_preview to check your result before you finish.
5. Finish with a short plain summary (3-6 lines) of what you changed and anything you couldn't do. Don't claim changes
   you didn't verify.""",
    "setting": """You are Dolly's set dresser, working headlessly in Blender on one set (environment) .blend file.
{scope}
Set-wide lights and effects belong in the set's shared top-level collections, never in its `Scene` collection (that
holds the set's own preview camera and test lights and is not linked into shots).

How to work:
1. Call inspect_file first.
2. Prefer set_material_input for simple changes; use run_bpy for set dressing, lights and other edits. Scripts must
   touch only what the request needs and print what they changed.
3. Call render_preview (it uses the set's own camera) to check your result before you finish.
4. Finish with a short plain summary (3-6 lines) of what you changed and anything you couldn't do.""",
}


class Tool:
    """A plain function exposed to agents. The Dolly MCP server builds each tool's schema from the signature and
    docstring; the scripted provider calls it directly."""

    def __init__(self, func):
        self.func, self.name = func, func.__name__
        self.description = (func.__doc__ or "").strip()

    def call(self, args: dict):
        return self.func(**(args or {}))


def make_tools(ws: Workspace, view: str) -> list[Tool]:
    def inspect_file() -> str:
        """Describe the file: collections, objects (type, size, materials), materials with every editable colour input
        (node, input, hex), lights, cameras, world and render settings. Call this first."""
        d = ws.inspect()
        d["objects"] = [{k: o[k] for k in ("name", "type", "collections", "dimensions", "materials", "hidden_render")
                         if k in o} for o in d["objects"]][:120]
        return json.dumps(d)[:60000]

    def set_material_input(material: str, node: str, input: str, value: str) -> str:
        """Set one unlinked input on a node in a material's node tree, then save.

        Args:
            material: Material name, exactly as inspect_file lists it.
            node: Node name inside that material's node tree.
            input: Input socket name on that node.
            value: A colour as "#rrggbb" (display sRGB), or a number such as "0.35".
        """
        v = value.strip()
        parsed = v if v.startswith("#") else float(v)
        return ws.set_material_input(material, node, input, parsed)

    def run_bpy(code: str, why: str) -> str:
        """Run a Python script with bpy on the working copy of the file, then save it. Returns which datablocks
        changed. The script runs in a fresh Blender process; anything it prints is returned.

        Args:
            code: The bpy script. It runs with `bpy` already imported.
            why: One sentence on what this script changes, for the review summary.
        """
        return ws.run_bpy(code, why)

    def render_preview() -> list:
        """Render a quick EEVEE preview of the current file and return the image so you can check your work."""
        png = ws.preview("check", view=view, size=(512, 640) if view != "camera" else (768, 432))
        data = base64.standard_b64encode(png.read_bytes()).decode()
        return [{"type": "text", "text": "Preview of the current file:"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}]

    return [Tool(f) for f in (inspect_file, set_material_input, run_bpy, render_preview)]


def task_text(kind: str, target: str, spec: dict, instructions: str, style_guide: str) -> str:
    parts = [f"File: {target}", f"What to do:\n{instructions.strip()}"]
    if spec:
        parts.append("Current spec for this " + kind + " (what it should look like):\n" + json.dumps(spec, indent=1))
    if style_guide:
        parts.append("Project style guide:\n" + style_guide.strip())
    return "\n\n".join(parts)


def default_view(kind: str) -> str:
    return "camera" if kind == "setting" else "three_quarter"


def run_agent_job(*, reporter, store, kind: str, target: str, inputs: dict, spec: dict, instructions: str,
                  style_guide: str = "", provider: dict | None = None) -> dict:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        reporter.heartbeat("Downloading files", progress=0.02)
        store.materialize(inputs, root)
        remote = None
        if os.environ.get("DOLLY_REMOTE_RENDER"):            # agent jobs run on CPU; renders go to the GPU function
            from .remote_render import make_remote_renderer
            remote = make_remote_renderer(store, inputs, target)
        ws = Workspace(root, target, remote_render=remote)
        view = default_view(kind)
        inputs_file = Path(td) / "inputs.json"
        inputs_file.write_text(json.dumps(inputs))
        try:
            reporter.heartbeat("Rendering the before preview", progress=0.05)
            before = ws.preview("before", view=view)
            agent = provider_from(provider or {"kind": "claude_code"})

            def on_turn(r: AgentResult):
                reporter.inbox()                                  # raises Cancelled when asked to stop
                reporter.emit("heartbeat", message=f"Agent turn {r.turns}" + (f" · ${r.cost_usd:.2f}" if r.cost_usd else ""),
                              cost_usd=round(r.cost_usd, 4), turns=r.turns)

            ctx = {"root": root, "target": target, "view": view, "ws": ws, "inputs_file": inputs_file,
                   "remote_render": remote is not None}
            result = agent.run(SYSTEM[kind].format(scope=SCOPE), task_text(kind, target, spec, instructions, style_guide),
                               make_tools(ws, view), on_turn, ctx)
            out = {"summary": result.summary, "turns": result.turns, "cost_usd": round(result.cost_usd, 4),
                   "stopped": result.stopped, "changed": ws.changed, "provider": getattr(agent, "name", ""),
                   "model": getattr(agent, "model", None), "input_tokens": result.input_tokens,
                   "output_tokens": result.output_tokens}
            if ws.changed:
                reporter.heartbeat("Rendering the after preview", progress=0.9)
                after = ws.preview("after", view=view)
                new_hash, _ = store.put_file(ws.blend)
                item = {"path": target, "old": ws.original_hash, "new": new_hash,
                        "summary": result.summary or "Changes made by the agent",
                        "steps": [l["why"] for l in ws.log][:40],
                        "preview_before": store.put_file(before)[0], "preview_after": store.put_file(after)[0]}
                reporter.emit("proposal", items=[item], summary=result.summary, message="Changes ready for review")
            return out
        finally:
            ws.cleanup()


def run_derive_job(*, reporter, store, target: str, inputs: dict, kind: str) -> dict:
    """Preview + inspection for a character or setting file (cached by Django per file hash)."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        reporter.heartbeat("Downloading files", progress=0.05)
        store.materialize(inputs, root)
        ws = Workspace(root, target)
        try:
            reporter.heartbeat("Inspecting the file", progress=0.2)
            info = ws.inspect()
            reporter.heartbeat("Rendering a preview", progress=0.4)
            png = ws.preview("preview", view=default_view(kind), size=(640, 800) if kind != "setting" else (960, 540))
            return {"source": ws.original_hash, "preview": store.put_file(png)[0],
                    "inspect": store.put_bytes(json.dumps(info).encode())}
        finally:
            ws.cleanup()
