"""Dolly's Blender tools as an MCP server (stdio), for agents driven by Claude Code (or any MCP client).

    python -m dolly_worker.mcp_server --root DIR --target characters/x/x.blend --view three_quarter --log steps.json

It serves the same four tools as the other providers (built by ``agent.make_tools``) on a Workspace over the same
files, and appends every change to ``--log`` so the job can list the steps in its proposal.
"""
from __future__ import annotations

import argparse
import base64
import functools
import json
import os
from pathlib import Path


def build_server(root: str, target: str, view: str, log_path: str | None, remote_render=None,
                 computer_use: bool = False, gui: bool = True):
    from mcp.server.mcpserver import Image, MCPServer

    from .agent import make_tools
    from .blender import Workspace

    if computer_use:
        from .live import LiveWorkspace
        ws = LiveWorkspace(Path(root), target, gui=gui, remote_render=remote_render)
    else:
        ws = Workspace(Path(root), target, remote_render=remote_render)
    server = MCPServer("dolly", instructions="Blender tools for one Dolly character or set file.")

    def flush_log():
        if log_path:
            Path(log_path).write_text(json.dumps(ws.log))

    for tool in make_tools(ws, view):
        @functools.wraps(tool.func)                     # same name, docstring and signature -> same input schema
        def adapted(*args, __func=tool.func, **kwargs):
            out = __func(*args, **kwargs)
            flush_log()
            if isinstance(out, list):                   # Anthropic-style content blocks -> MCP content
                return [Image(data=base64.standard_b64decode(b["source"]["data"]), format="png") if b.get("type") == "image"
                        else b.get("text", "") for b in out]
            return out

        server.add_tool(adapted, name=tool.name, description=tool.description, structured_output=False)
    return server, ws


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--view", default="three_quarter")
    ap.add_argument("--log", default=None)
    ap.add_argument("--computer-use", action="store_true", help="live GUI Blender on a virtual screen + screen tools")
    a = ap.parse_args()
    remote = None
    if os.environ.get("DOLLY_REMOTE_RENDER") and os.environ.get("DOLLY_JOB_INPUTS"):
        from dolly_core.config import store_from_env
        from .remote_render import make_remote_renderer
        remote = make_remote_renderer(store_from_env(), json.loads(Path(os.environ["DOLLY_JOB_INPUTS"]).read_text()), a.target)
    server, ws = build_server(a.root, a.target, a.view, a.log, remote, computer_use=a.computer_use)
    if a.computer_use:
        # the harness may close or kill us at the end: keep on-screen changes either way
        import atexit
        import signal
        done = []

        def finish(*_):
            if not done:
                done.append(1)
                try:
                    ws.note_gui_change("GUI: final save")
                    ws.cleanup()
                finally:
                    if a.log:
                        Path(a.log).write_text(json.dumps(ws.log))
        atexit.register(finish)
        signal.signal(signal.SIGTERM, lambda *_: (finish(), os._exit(0)))
    server.run("stdio")


if __name__ == "__main__":
    main()
