"""Project settings (Meta). Stored sparsely on Project.settings: a key that isn't set takes its default here, so new
settings reach existing projects without a migration."""
from __future__ import annotations

DEFAULTS = {
    # an agent's proposed fix from a review gets reviewed itself (render + AI review) before you look at it
    "review_proposals": True,
}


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
        want = type(DEFAULTS[k])
        if want is float and isinstance(v, int) and not isinstance(v, bool):
            v = float(v)
        if not isinstance(v, want) or (want is int and isinstance(v, bool)):
            raise ValueError(f"{k} must be a {want.__name__}")
        clean[k] = v
    project.settings = {**(project.settings or {}), **clean}
    project.save(update_fields=["settings", "updated"])
    return resolved(project)
