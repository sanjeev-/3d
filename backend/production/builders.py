"""Spawn arguments for agent and preview jobs (see jobs.services.BUILDERS)."""
from dolly_core.config import store_from_env
from projects.revisions import files_at
from .services import catalog, inputs_for, style_guide


def _resolve(project, target):
    area, _, slug = target.partition("/")
    kind = {"characters": "character", "settings": "setting"}.get(area)
    if not kind or not slug:
        raise ValueError(f"target must be characters/<slug> or settings/<slug>, not {target!r}")
    store = store_from_env()
    files = files_at(project)
    entry = next((e for e in catalog(project, kind, store, files) if e["slug"] == slug), None)
    if not entry or not entry["blend"]:
        raise ValueError(f"{target} has no .blend file yet")
    return kind, slug, store, files, entry


def agent(project, target, params):
    kind, slug, store, files, entry = _resolve(project, target)
    params["base_revision"] = project.head_revision
    return {"kind": kind, "target": entry["blend"], "inputs": inputs_for(files, kind, slug), "spec": entry["spec"],
            "instructions": params.get("instructions", ""), "style_guide": style_guide(files, store),
            "provider": params.get("provider") or {"kind": "claude_code"}, "control": params.get("control") or "scripts"}


def preview(project, target, params):
    kind, slug, store, files, entry = _resolve(project, target)
    params["source"] = entry["blend_hash"]
    return {"target": entry["blend"], "inputs": inputs_for(files, kind, slug), "kind": kind}


def scene(project, target, params):
    from .services import catalog, scene_inputs, scene_source
    area, _, slug = target.partition("/")
    if area != "scenes" or not slug:
        raise ValueError(f"target must be scenes/<slug>, not {target!r}")
    files = files_at(project)
    entry = next((e for e in catalog(project, "scene", None, files) if e["slug"] == slug), None)
    if not entry or not entry["blend"]:
        raise ValueError(f"{target} has no .blend file")
    inputs = scene_inputs(files, slug)
    params["source"] = scene_source(inputs)
    return {"target": entry["blend"], "inputs": inputs, "source": params["source"]}


def _scene_base(project, target, params):
    """Inputs for a job on scenes/<slug>, plus the Scene sheet the edits were made against (its blob hash)."""
    from .models import DerivedFile
    from .services import catalog, scene_inputs, scene_source
    area, _, slug = target.partition("/")
    files = files_at(project)
    entry = next((e for e in catalog(project, "scene", None, files) if e["slug"] == slug), None) if area == "scenes" else None
    if not entry or not entry["blend"]:
        raise ValueError(f"{target} has no .blend file")
    inputs = scene_inputs(files, slug)
    src = scene_source(inputs)
    sheet = DerivedFile.objects.filter(project=project, source_hash=src, kind="sheet").first()
    if params.get("source") and params["source"] != src:
        raise ValueError("The scene changed since you opened it (another edit or a save from Blender). Reload it and redo the edits.")
    if sheet is None:
        raise ValueError("The scene isn't prepared yet; open it again in a minute.")
    return entry, inputs, sheet.blob


def apply_edits(project, target, params):
    edits = params.get("edits")
    if not isinstance(edits, list) or not edits:
        raise ValueError("No edits to apply.")
    entry, inputs, sheet = _scene_base(project, target, params)
    return {"target": entry["blend"], "inputs": inputs, "edits": edits, "base_sheet": sheet}


def look(project, target, params):
    entry, inputs, sheet = _scene_base(project, target, params)
    if not params.get("camera"):
        raise ValueError("Choose a camera.")
    return {"target": entry["blend"], "inputs": inputs, "edits": params.get("edits") or [], "base_sheet": sheet,
            "camera": params["camera"], "frame": int(params.get("frame", 1))}
