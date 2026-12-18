"""Characters and settings, as found in the project's files and cross-checked against the screenplay.

Layout (DOLLY.md section 6.2): characters/<slug>/<slug>.blend + character.json, settings/<slug>/<slug>.blend +
setting.json. Folders starting with "_" (e.g. settings/_library) are shared libraries, not characters or settings.
The JSON spec is what the UI edits; it lives in the project revision like any other file.
"""
from __future__ import annotations

import json
import re
from typing import Dict, Optional

from projects.models import Project
from projects.revisions import commit, files_at

AREAS = {"character": "characters", "setting": "settings", "scene": "scenes"}
SPEC = {"character": "character.json", "setting": "setting.json", "scene": "scene.json"}
# shared files any character/setting job may need (linked libraries, materials, style)
SHARED_PREFIXES = ("library/", "style/", "characters/_library/", "settings/_library/", "props/")


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s or "untitled"


def norm(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", name.upper()).strip()


def catalog(project: Project, kind: str, store=None, files: Optional[Dict[str, str]] = None) -> list[dict]:
    files = files if files is not None else (files_at(project) if project.head_revision else {})
    area = AREAS[kind] + "/"
    out: dict[str, dict] = {}
    for path, h in files.items():
        if not path.startswith(area):
            continue
        parts = path.split("/")
        if len(parts) < 3 or parts[1].startswith("_"):
            continue
        slug = parts[1]
        e = out.setdefault(slug, {"slug": slug, "blend": None, "blend_hash": None, "spec_path": None,
                                  "spec_hash": None, "files": 0})
        e["files"] += 1
        rest = "/".join(parts[2:])
        if rest == SPEC[kind]:
            e["spec_path"], e["spec_hash"] = path, h
        elif rest.endswith(".blend") and "/" not in rest and (e["blend"] is None or rest == f"{slug}.blend"):
            e["blend"], e["blend_hash"] = path, h
    for e in out.values():
        spec = {}
        if e["spec_hash"] and store is not None:
            try:
                spec = json.loads(store.get_bytes(e["spec_hash"]))
            except Exception:
                spec = {}
        e["spec"] = spec
        # scene files keep their own name (sh010); characters and sets read better title-cased (viktor -> Viktor)
        e["name"] = spec.get("name") or (e["slug"] if kind == "scene" else e["slug"].replace("_", " ").title())
        e["aliases"] = [a for a in spec.get("aliases", []) if isinstance(a, str)]
    return sorted(out.values(), key=lambda e: e["name"].lower())


def match_characters(chars: list[dict], cues: list[dict]) -> dict:
    """cues: [{"name": "VIKTOR", "scenes": [0, 4]}]. Matches on slug, name or any alias (case/punctuation-insensitive)."""
    keys = {}
    for c in chars:
        for k in [c["slug"], c["name"], *c["aliases"]]:
            keys[norm(k)] = c["slug"]
    matched, missing = {}, []
    for cue in cues:
        slug = keys.get(norm(cue["name"]))
        if slug:
            m = matched.setdefault(slug, {"cues": [], "scenes": set()})
            m["cues"].append(cue["name"]); m["scenes"].update(cue["scenes"])
        else:
            missing.append(cue)
    return {"matched": {k: {"cues": v["cues"], "scenes": sorted(v["scenes"])} for k, v in matched.items()},
            "missing": missing}


def match_settings(settings: list[dict], locations: list[dict]) -> dict:
    """A setting matches a scene-heading location if an alias equals it, or every word of its slug/name is in it
    ('lounge' matches 'PRIVATE CLUB - LOUNGE')."""
    matched, missing = {}, []
    for loc in locations:
        words = set(norm(loc["name"]).split())
        hit = None
        for s in settings:
            if any(norm(a) == norm(loc["name"]) for a in s["aliases"]):
                hit = s["slug"]; break
            for k in (s["slug"].replace("_", " "), s["name"]):
                kw = set(norm(k).split())
                if kw and kw <= words:
                    hit = s["slug"]; break
            if hit:
                break
        if hit:
            m = matched.setdefault(hit, {"locations": [], "scenes": set()})
            m["locations"].append(loc["name"]); m["scenes"].update(loc["scenes"])
        else:
            missing.append(loc)
    return {"matched": {k: {"locations": v["locations"], "scenes": sorted(v["scenes"])} for k, v in matched.items()},
            "missing": missing}


def inputs_for(files: Dict[str, str], kind: str, slug: str) -> Dict[str, str]:
    """Everything a job on characters/<slug> or settings/<slug> needs: its own folder plus shared libraries."""
    own = f"{AREAS[kind]}/{slug}/"
    return {p: h for p, h in files.items() if p.startswith(own) or p.startswith(SHARED_PREFIXES)}


def save_spec(project: Project, kind: str, slug: str, spec: dict, user, store) -> int:
    files = files_at(project) if project.head_revision else {}
    path = f"{AREAS[kind]}/{slug}/{SPEC[kind]}"
    h = store.put_bytes(json.dumps(spec, indent=1, sort_keys=True).encode())
    if files.get(path) == h:
        return project.head_revision
    rev = commit(project, dict(files, **{path: h}), f"Update {kind} spec: {spec.get('name', slug)}",
                 getattr(user, "username", None) or "dolly", expected_parent=project.head_revision, store=store)
    return rev.number


def style_guide(files: Dict[str, str], store) -> str:
    h = files.get("style/guide.md")
    return store.get_bytes(h).decode("utf-8", "replace") if h and store is not None else ""


def scene_inputs(files: Dict[str, str], slug: str) -> Dict[str, str]:
    """A scene links sets and characters by relative path: give it its folder, every set and character file, and the
    shared libraries (not other scenes, the screenplay or reference material)."""
    own = f"scenes/{slug}/"
    keep = (own, "settings/", "characters/") + SHARED_PREFIXES
    return {p: h for p, h in files.items() if p.startswith(keep)
            and not (p.endswith((".mp4", ".mov", ".png", ".jpg", ".csv")) and not p.startswith(own))}


def scene_source(inputs: Dict[str, str]) -> str:
    """Cache key for a scene's derived files: changes when the scene or anything it can link changes."""
    import hashlib
    return hashlib.sha256(json.dumps(sorted(inputs.items())).encode()).hexdigest()
