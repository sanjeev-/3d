"""Agent and derive jobs. Pure Python + headless Blender; Modal wiring lives in workers/app.py.

An agent job works on a copy of one target .blend. If the file changed, it renders before/after previews, uploads the
new file and previews as blobs, and emits a ``proposal`` event; Django turns that into a changeset for review. Nothing
is committed to the project until you approve it.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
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
    "character_fix": """You are Dolly's character TD, working headlessly in Blender on one character or base-model .blend.
The filmmaker ran a realism review and chose the issues below for you to fix. Fix exactly those, as craft fixes, and
nothing else: don't change the character's design, colours, costume or hair style unless an issue says so, never touch
cameras, and don't link or remove things.

What you may change, as the issues need: shape keys (e.g. strengthen an expression by scaling its offsets from the
Basis: co = basis + (co - basis) * k; make a blink close fully), vertex weights, mesh shape and proportions (keep the
rig and mesh in step: if you move a joint, move the bone too), bone rolls and rest orientation, and the file's own
animation (e.g. its walk cycle: arm swing, foot roll, pelvis motion), keyframe by keyframe.

How to work:
1. inspect_file first; read the relevant shape keys, bones, modifiers and actions before changing anything.
2. One issue at a time with run_bpy. Scripts must be idempotent, change only what the issue needs, and print what
   they changed with numbers (e.g. "eyeBlinkLeft offsets x2.1, upper lid now meets lower lid within 0.4 mm").
3. Check each fix with render_preview (and, for face keys, by setting the key to 1 temporarily in the script that
   renders). Undo anything that made it worse.
4. Finish with a short report: per issue, what you changed and how you verified it, and anything you couldn't do
   well with these tools (e.g. a re-sculpt that needs an artist in Blender). Facts only; no design opinions.""",
    "shot": """You are Dolly's stage manager, working headlessly in Blender on one new shot .blend file. Dolly has already
linked the set (under `SET • <set>`) and each character in the shot (under `CHAR • <name>`, linked with a library
override so they can be moved), and added a starting camera.

Your only job is a first best guess at where the script says each character is in this shot: move each
character's root object (its rig) and turn it to face the way the script implies, e.g. at the chair the action
mentions, or at the bar. Keep feet on the floor and keep them out of the furniture. If the script doesn't say where
someone is, leave them where Dolly put them and say so. You make no creative decisions and suggest none.

Never touch the camera (position, aim, lens: the director frames the shot), never add or change animation or poses,
never edit the set or the character files, and don't link or remove anything.

How to work:
1. Call inspect_file to see the objects and where the furniture is (names and positions).
2. Move characters with run_bpy: change only `location` and `rotation_euler.z` of each character's root object
   (`bpy.data.collections["CHAR • Viktor"]`; its objects with no parent). Print what you moved.
3. Call render_preview to check nobody is inside furniture or under the floor. Don't judge or mention framing.
4. Finish with a short factual summary (2-5 lines): where you put each character and the script line it comes from.
   No advice, opinions or suggestions about framing, composition, performance or story: those are the director's.""",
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

    def render_preview(view_name: str = "", frame: int = 0) -> list:
        """Render a quick EEVEE preview of the current file and return the image so you can check your work.

        view_name: "" for the default view, or front | three_quarter | side | back | face (a close-up of the head,
        for checking expressions and shading) | camera. frame: the frame to render (0 = the current frame), e.g. to
        check a pose anywhere in a walk cycle. Check every phase of an animation, across its whole range."""
        v = view_name or view
        size = (768, 432) if v == "camera" else (640, 640) if v == "face" else (512, 640)
        png = ws.preview(f"check-{v}-{frame}", view=v, size=size, frame=frame or None)
        data = base64.standard_b64encode(png.read_bytes()).decode()
        return [{"type": "text", "text": f"Preview of the current file ({v}{f', frame {frame}' if frame else ''}):"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}]

    tools = [inspect_file, set_material_input, run_bpy, render_preview]
    computer = getattr(ws, "computer", None)
    if computer is not None:
        tools += computer_tools(ws, computer)
    return [Tool(f) for f in tools]


COMPUTER_PROMPT = """
You also have computer use: Blender's GUI is open on a {w}x{h} screen showing this same file, live. Scripts and
on-screen actions act on the same session. Prefer scripts (run_bpy, set_material_input) for anything you can express
in code; use the screen for visual, GUI-only work (node editor wiring, checking a panel, dealing with a popup). Every
action returns a new screenshot; coordinates are pixels in that screenshot. Call save_file before you finish."""


def computer_tools(ws, computer):
    import time
    from .live import SCREEN

    def shot(note: str) -> list:
        time.sleep(0.4)                                       # let Blender redraw
        changed = ws.note_gui_change(note)
        data = base64.standard_b64encode(ws.screenshot()).decode()
        text = note + (f" Changed: {', '.join(changed[:12])}." if changed else "")
        return [{"type": "text", "text": text},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}]

    def screenshot() -> list:
        """Take a screenshot of Blender's window (the whole virtual screen)."""
        return shot(f"Screen is {SCREEN[0]}x{SCREEN[1]}.")

    def click(x: int, y: int, button: str = "left", double: bool = False) -> list:
        """Click at a point on the screen, then return a new screenshot.

        Args:
            x: Pixels from the left of the screenshot.
            y: Pixels from the top of the screenshot.
            button: "left", "middle" or "right".
            double: Double-click instead of a single click.
        """
        computer.click(x, y, button, double)
        return shot(f"GUI: {'double-' if double else ''}{button} click at ({x}, {y}).")

    def drag(x1: int, y1: int, x2: int, y2: int, button: str = "left") -> list:
        """Press at (x1, y1), move to (x2, y2) and release, then return a new screenshot. Use for sliders, node links
        and moving panels.

        Args:
            x1: Start x in pixels.
            y1: Start y in pixels.
            x2: End x in pixels.
            y2: End y in pixels.
            button: "left", "middle" or "right".
        """
        computer.drag(x1, y1, x2, y2, button)
        return shot(f"GUI: drag ({x1}, {y1}) -> ({x2}, {y2}).")

    def scroll(x: int, y: int, direction: str = "down", amount: int = 3) -> list:
        """Scroll the mouse wheel over a point, then return a new screenshot.

        Args:
            x: Pixels from the left.
            y: Pixels from the top.
            direction: "up" or "down".
            amount: Number of wheel steps (1-20).
        """
        computer.scroll(x, y, direction, amount)
        return shot(f"GUI: scroll {direction} x{amount} at ({x}, {y}).")

    def type_text(text: str) -> list:
        """Type text into whatever has focus (a field you clicked), then return a new screenshot.

        Args:
            text: The text to type.
        """
        computer.type_text(text)
        return shot(f"GUI: typed {text[:40]!r}.")

    def key(combo: str) -> list:
        """Press a key or shortcut in xdotool syntax, e.g. "Return", "Escape", "ctrl+z", "shift+a", "Tab"; then
        return a new screenshot.

        Args:
            combo: The key or key combination.
        """
        computer.key(combo)
        return shot(f"GUI: key {combo}.")

    def save_file() -> str:
        """Save the file (keeps on-screen changes). Call this before you finish."""
        ws.note_gui_change("GUI: save")
        return ws.save()

    return [screenshot, click, drag, scroll, type_text, key, save_file]


def task_text(kind: str, target: str, spec: dict, instructions: str, style_guide: str) -> str:
    if kind == "shot":
        lines = "\n".join(f"  [{e['type']}] {e['text']}" for e in spec.get("lines", []))
        parts = [f"File: {target}", f"Scene: {spec.get('scene_heading', '')}",
                 f"Shot {spec.get('shot')}: {spec.get('title', '')} ({spec.get('size', '')}). {spec.get('description', '')}",
                 "Characters in this shot: " + (", ".join(c["name"] for c in spec.get("characters", [])) or "none"),
                 f"The script for this shot:\n{lines}",
                 "Place the characters as the script describes." + (f"\nThe director adds: {instructions.strip()}" if instructions.strip() else "")]
        return "\n\n".join(parts)
    parts = [f"File: {target}", f"What to do:\n{instructions.strip()}"]
    if spec:
        parts.append("Current spec for this " + kind + " (what it should look like):\n" + json.dumps(spec, indent=1))
    if style_guide:
        parts.append("Project style guide:\n" + style_guide.strip())
    return "\n\n".join(parts)


def default_view(kind: str) -> str:
    return "camera" if kind in ("setting", "shot") else "three_quarter"


def run_agent_job(*, reporter, store, kind: str, target: str, inputs: dict, spec: dict, instructions: str,
                  style_guide: str = "", provider: dict | None = None, control: str = "scripts", gui: bool = True) -> dict:
    """control: "scripts" (bpy tools, default) or "computer_use" (bpy tools + a live GUI Blender on a virtual screen).
    ``gui=False`` runs the live session headless (tests on machines without a display)."""
    if control not in ("scripts", "computer_use"):
        raise ValueError(f"unknown control {control!r}")
    computer_use = control == "computer_use"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        reporter.heartbeat("Downloading files", progress=0.02)
        store.materialize(inputs, root)
        new_file = kind == "shot" and not (root / target).exists()
        if new_file:                                          # a new shot: Dolly links the set and characters first
            from .shot import build_shot
            build_shot(root, target, spec, reporter)
        remote = None
        if os.environ.get("DOLLY_REMOTE_RENDER"):            # agent jobs run on CPU; renders go to the GPU function
            from .remote_render import make_remote_renderer
            remote = make_remote_renderer(store, inputs, target)
        ws = Workspace(root, target, remote_render=remote)
        view = default_view(kind)
        inputs_file = Path(td) / "inputs.json"
        inputs_file.write_text(json.dumps(inputs))
        live = None
        try:
            reporter.heartbeat("Rendering the before preview", progress=0.05)
            before = ws.preview("before", view=view)
            agent = provider_from(provider or {"kind": "claude_code"})
            # the scripted provider calls tools in this process, so the live session lives here; harnesses get it from
            # the Dolly MCP server they launch (mcp_server --computer-use)
            if computer_use and getattr(agent, "name", "") == "scripted":
                from .live import LiveWorkspace
                reporter.heartbeat("Opening Blender on the virtual screen", progress=0.07)
                live = LiveWorkspace(root, target, gui=gui, remote_render=remote)

            def on_turn(r: AgentResult):
                reporter.inbox()                                  # raises Cancelled when asked to stop
                reporter.emit("heartbeat", message=f"Agent turn {r.turns}" + (f" · ${r.cost_usd:.2f}" if r.cost_usd else ""),
                              cost_usd=round(r.cost_usd, 4), turns=r.turns)

            ctx = {"root": root, "target": target, "view": view, "ws": ws, "inputs_file": inputs_file,
                   "remote_render": remote is not None}
            system = SYSTEM[kind].format(scope=SCOPE)
            if computer_use:
                from .live import SCREEN
                system += COMPUTER_PROMPT.format(w=SCREEN[0], h=SCREEN[1])
            result = agent.run(system, task_text(kind, target, spec, instructions, style_guide),
                               make_tools(live or ws, view), on_turn, dict(ctx, computer_use=computer_use))
            if live is not None:
                ws.log = live.log
                live.cleanup()                                     # saves and closes the session
                live = None
            out = {"summary": result.summary, "turns": result.turns, "cost_usd": round(result.cost_usd, 4), "control": control,
                   "stopped": result.stopped, "changed": ws.changed, "provider": getattr(agent, "name", ""),
                   "model": getattr(agent, "model", None), "input_tokens": result.input_tokens,
                   "output_tokens": result.output_tokens}
            if ws.changed or new_file:
                reporter.heartbeat("Rendering the after preview", progress=0.9)
                after = ws.preview("after", view=view)
                new_hash, _ = store.put_file(ws.blend)
                item = {"path": target, "old": "" if new_file else ws.original_hash, "new": new_hash,
                        "summary": result.summary or ("New shot file" if new_file else "Changes made by the agent"),
                        "steps": [l["why"] for l in ws.log][:40],
                        "preview_before": store.put_file(before)[0], "preview_after": store.put_file(after)[0]}
                reporter.emit("proposal", items=[item], summary=result.summary, message="Changes ready for review")
            return out
        finally:
            if live is not None:                                   # failed or cancelled mid-run: close Blender + display
                live.session.close()
                shutil.rmtree(live.scratch, ignore_errors=True)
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
