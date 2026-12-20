"""Shared by Django and the workers: what a scene job needs, and the cache key for a scene's derived files."""
from __future__ import annotations

import hashlib
import json
from typing import Dict

# shared files any character/set/scene job may need (linked libraries, materials, style)
AUDIO = (".wav", ".mp3", ".m4a", ".aac", ".aif", ".aiff")
SHARED_PREFIXES = ("library/", "style/", "characters/_library/", "settings/_library/", "props/")


def scene_inputs(files: Dict[str, str], slug: str) -> Dict[str, str]:
    """A scene links sets and characters by relative path: its own folder, every set and character file and the shared
    libraries (not other scenes, the screenplay or reference material, nor big media outside its folder)."""
    own = f"scenes/{slug}/"
    keep = (own, "settings/", "characters/") + SHARED_PREFIXES

    def wanted(p: str) -> bool:
        if not p.startswith(keep):
            return False
        if p.startswith("characters/") and "/voice/" in p:
            return False                  # a character's voice recordings: dialogue material, not linked by Blender
        if p.startswith(own):
            # Blender needs the shot, its audio (sound strips) and anything else it references, but not video takes,
            # capture data or the performance list
            return not (p.lower().endswith((".mov", ".mp4", ".m4v", ".csv")) or p == own + "performance.json"
                        or (p.startswith(own + "performance/") and not p.lower().endswith(AUDIO)))
        return not p.endswith((".mp4", ".mov", ".png", ".jpg", ".csv"))
    return {p: h for p, h in files.items() if wanted(p)}


def scene_source(inputs: Dict[str, str]) -> str:
    """Changes when the scene or anything it can link changes. Performance uploads (scenes/<shot>/performance/) don't
    count: they only matter once applied, and applying changes the .blend itself."""
    return hashlib.sha256(json.dumps(sorted((p, h) for p, h in inputs.items() if "/performance/" not in p)).encode()).hexdigest()
