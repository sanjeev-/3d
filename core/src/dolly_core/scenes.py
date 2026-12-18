"""Shared by Django and the workers: what a scene job needs, and the cache key for a scene's derived files."""
from __future__ import annotations

import hashlib
import json
from typing import Dict

# shared files any character/set/scene job may need (linked libraries, materials, style)
SHARED_PREFIXES = ("library/", "style/", "characters/_library/", "settings/_library/", "props/")


def scene_inputs(files: Dict[str, str], slug: str) -> Dict[str, str]:
    """A scene links sets and characters by relative path: its own folder, every set and character file and the shared
    libraries (not other scenes, the screenplay or reference material, nor big media outside its folder)."""
    own = f"scenes/{slug}/"
    keep = (own, "settings/", "characters/") + SHARED_PREFIXES
    return {p: h for p, h in files.items() if p.startswith(keep)
            and not (p.endswith((".mp4", ".mov", ".png", ".jpg", ".csv")) and not p.startswith(own))}


def scene_source(inputs: Dict[str, str]) -> str:
    """Changes when the scene or anything it can link changes."""
    return hashlib.sha256(json.dumps(sorted(inputs.items())).encode()).hexdigest()
