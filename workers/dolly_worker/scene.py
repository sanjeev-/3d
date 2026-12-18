"""Scene preparation (phase 4a): the Scene sheet, the Draft GLB and a thumbnail for one scene .blend.

Runs on CPU (sheet + glTF export need no GPU); the thumbnail is rendered by the GPU function through the scene's own
camera. ``source`` is the hash Django computed over the scene and everything it links, echoed back as the cache key.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .blender import SCRIPTS, Workspace, run


def run_scene_job(*, reporter, store, target: str, inputs: dict, source: str, frame_step: int = 2) -> dict:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        reporter.heartbeat("Downloading the scene and what it links", progress=0.05)
        store.materialize(inputs, root)
        blend = root / target
        remote = None
        if os.environ.get("DOLLY_REMOTE_RENDER"):
            from .remote_render import make_remote_renderer
            remote = make_remote_renderer(store, inputs, target)
        ws = Workspace(root, target, remote_render=remote)
        try:
            reporter.heartbeat("Reading the scene", progress=0.15)
            sheet_path = Path(td) / "sheet.json"
            run(blend, SCRIPTS / "scene_sheet.py", str(sheet_path))
            sheet = json.loads(sheet_path.read_text())
            reporter.heartbeat("Exporting the Draft (3D preview)", progress=0.3)
            glb = Path(td) / "draft.glb"
            run(blend, SCRIPTS / "export_draft.py", str(glb), str(frame_step), timeout=1800)
            reporter.heartbeat("Rendering a thumbnail", progress=0.8)
            thumb = None
            try:
                w, h = sheet.get("resolution", [1920, 1080])
                thumb = ws.preview("thumb", view="camera", size=(640, max(1, round(640 * h / w))))
            except Exception as e:                       # a missing camera shouldn't lose the sheet and Draft
                reporter.heartbeat(f"No thumbnail: {e}"[:200])
            return {"source": source, "sheet": store.put_bytes(json.dumps(sheet).encode()),
                    "glb": store.put_file(glb)[0], "thumb": store.put_file(thumb)[0] if thumb else None,
                    "cameras": len(sheet.get("cameras", [])), "characters": [c["name"] for c in sheet.get("characters", [])]}
        finally:
            ws.cleanup()
