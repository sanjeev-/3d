"""Project settings (Meta). Stored sparsely on Project.settings: a key that isn't set takes its default here, so new
settings reach existing projects without a migration."""
from __future__ import annotations

import re

DEFAULTS = {
    # an agent's proposed fix from a review gets reviewed itself (render + AI review) before you look at it
    "review_proposals": True,
    # delivery format for new shot files (VISION.md: 2.39:1 scope at 24 fps); existing files keep their own
    "resolution": [1920, 804],
    "fps": 24,
    # the month's budget for Modal compute (jobs.budget estimates spend from job times at these rates)
    "budget_usd": 100.0,
    "gpu_usd_per_hour": 0.80,          # an L4 on Modal
    "cpu_usd_per_core_hour": 0.05,     # a CPU core with its memory
    # the Scrivener script this project is written in: {"id": its Scrivener ID, "name", "path": Dolly's copy}. The Mac
    # helper finds it by ID anywhere in writing/, so renaming or moving it there keeps the link
    "script": None,
}
FPS_CHOICES = (24, 25, 30, 48, 50, 60)       # whole numbers only: new shot files set Blender's fps directly


def _resolution(v):
    if (not isinstance(v, list) or len(v) != 2 or not all(isinstance(n, int) and not isinstance(n, bool) for n in v)
            or not all(16 <= n <= 8192 and n % 2 == 0 for n in v)):
        raise ValueError("resolution is [width, height]: even whole numbers of pixels, 16 to 8192")
    return v


def _fps(v):
    if isinstance(v, bool) or v not in FPS_CHOICES:
        raise ValueError(f"fps is one of {', '.join(map(str, FPS_CHOICES))}")
    return int(v)


def _money(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100000:
        raise ValueError("amounts are dollars, 0 or more")
    return float(v)


_UUID = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
_NAME = re.compile(r"^[^/\\\x00]{1,200}$")


def _script(v):
    """None (not linked) or {"id", "name"[, "path"]}; path defaults to screenplay/source/<name>.scriv."""
    if v is None:
        return None
    if not isinstance(v, dict) or not isinstance(v.get("id"), str) or not _UUID.match(v["id"].upper()) \
            or not isinstance(v.get("name"), str) or not _NAME.match(v["name"]):
        raise ValueError("script is null or {id: the Scrivener project's ID, name}")
    path = v.get("path") or f"screenplay/source/{v['name']}.scriv"
    if not isinstance(path, str) or not re.match(r"^screenplay/source/[^/]+\.scriv$", path):
        raise ValueError("script.path is screenplay/source/<name>.scriv")
    return {"id": v["id"].upper(), "name": v["name"], "path": path}


VALIDATE = {"script": _script, "resolution": _resolution, "fps": _fps, "budget_usd": _money, "gpu_usd_per_hour": _money, "cpu_usd_per_core_hour": _money}


def get(project, key: str):
    return (project.settings or {}).get(key, DEFAULTS[key])


def resolved(project) -> dict:
    return {k: get(project, k) for k in DEFAULTS}


def update(project, data: dict) -> dict:
    """Set the given keys (each must be a known setting, with a value of its default's type). Raises ValueError."""
    clean = {}
    for k, v in (data or {}).items():
        if k not in DEFAULTS:
            raise ValueError(f"unknown setting {k!r}")
        if k in VALIDATE:
            clean[k] = VALIDATE[k](v)
            continue
        want = type(DEFAULTS[k])
        if want is float and isinstance(v, int) and not isinstance(v, bool):
            v = float(v)
        if not isinstance(v, want) or (want is int and isinstance(v, bool)):
            raise ValueError(f"{k} must be a {want.__name__}")
        clean[k] = v
    project.settings = {**(project.settings or {}), **clean}
    fields = ["settings", "updated"]
    if "script" in clean and getattr(project, "scrivener_path", ""):
        project.scrivener_path = ""          # the old full-path setting: the linked script in writing/ replaces it
        fields.append("scrivener_path")
    project.save(update_fields=fields)
    return resolved(project)
