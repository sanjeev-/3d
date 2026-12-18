"""Create from base: a character's .blend as a copy of a style base model, restructured into Dolly's character-file
convention (core/blender/character_from_base.py). Deterministic; nothing about the look is decided."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from .blender import SCRIPTS, run


def run_from_base(*, reporter, store, base: str, inputs: dict, target: str, name: str) -> dict:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        reporter.heartbeat("Copying the base model", progress=0.1)
        store.materialize(inputs, root)
        out = root / target
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / base, out)
        reporter.heartbeat(f"Making {name}'s character file", progress=0.4)
        log = run(out, SCRIPTS / "character_from_base.py", name)
        kept = next((l.split("kept actions:", 1)[1].strip() for l in log.splitlines() if l.startswith("DOLLY_CHARACTER_OK")), "")
        return {"path": target, "new": store.put_file(out)[0], "base": base, "base_hash": inputs[base], "kept_actions": kept}
