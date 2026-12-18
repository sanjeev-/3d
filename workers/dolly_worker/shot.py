"""Building a new shot file before the agent places the characters (DOLLY.md: Scenes → Create shot file).

Deterministic, not the agent: link the set's top-level collections (never `Scene`) and its World, add a starting
camera at the set's own preview camera, and link each character with an override. The agent then only places the
characters from the script; the camera stays the director's.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .blender import SCRIPTS, BlenderError, run, run_empty


def offers(path: Path) -> dict:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "c.json"
        run(path, SCRIPTS / "collections_of.py", str(out))
        return json.loads(out.read_text())


def character_collection(name: str, info: dict, wanted: str | None) -> str:
    names = [c["name"] for c in info["collections"]]
    if wanted:
        if wanted not in names:
            raise BlenderError(f"{name}: character.json names collection {wanted!r}, but the file has {names}")
        return wanted
    rigs = [c["name"] for c in info["collections"] if c["armature"] and not c["hidden"] and not c["is_scene_collection"]]
    if len(rigs) == 1:
        return rigs[0]
    raise BlenderError(f"{name}: can't tell which collection is the character ({rigs or names}); set \"collection\" in "
                       f"its character.json")


def build_shot(root: Path, target: str, plan: dict, reporter=None) -> dict:
    """Create root/target from the plan built by Django (production.builders.shot_file)."""
    rel = lambda p: "//" + "../" * (len(Path(target).parts) - 1) + p
    set_file = root / plan["set"]["file"]
    if reporter:
        reporter.heartbeat("Reading the set", progress=0.03)
    s = offers(set_file)
    out = root / target
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "plan.json"
        p.write_text(json.dumps({"shot": plan["shot"], "fps": plan.get("fps", 24), "frames": plan.get("frames", 120),
                                 "resolution": plan.get("resolution", [1920, 1080]), "camera": s.get("camera"),
                                 "set": {"name": plan["set"]["name"], "path": rel(plan["set"]["file"]), "world": s.get("world"),
                                         "collections": [c["name"] for c in s["collections"] if not c["is_scene_collection"]]}}))
        if reporter:
            reporter.heartbeat("Linking the set", progress=0.05)
        run_empty(SCRIPTS / "new_shot.py", str(p), str(out))
        chars = []
        for c in plan.get("characters", []):
            info = offers(root / c["file"])
            chars.append({"name": c["name"], "path": rel(c["file"]), "collection": character_collection(c["name"], info, c.get("collection"))})
        linked = []
        if chars:
            if reporter:
                reporter.heartbeat("Linking the characters", progress=0.07)
            cj = Path(td) / "chars.json"
            cj.write_text(json.dumps(chars))
            res = run(out, SCRIPTS / "link_characters.py", str(cj))
            line = next((l for l in res.splitlines() if l.startswith("DOLLY_LINKED ")), None)
            if not line:
                raise BlenderError(res[-3000:])
            linked = json.loads(line.split(" ", 1)[1])
    return {"characters": linked, "camera": s.get("camera")}
