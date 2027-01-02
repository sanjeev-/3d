"""Scene preparation (phase 4a): the Scene sheet, the Draft GLB and a thumbnail for one scene .blend.

Runs on CPU (sheet + glTF export need no GPU); the thumbnail is rendered by the GPU function through the scene's own
camera. ``source`` is the hash Django computed over the scene and everything it links, echoed back as the cache key.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from dolly_core.scenes import scene_source

from .blender import SCRIPTS, BlenderError, Workspace, run


def _workspace(store, inputs: dict, target: str, root: Path) -> Workspace:
    remote = None
    if os.environ.get("DOLLY_REMOTE_RENDER"):
        from .remote_render import make_remote_renderer
        remote = make_remote_renderer(store, inputs, target)
    return Workspace(root, target, remote_render=remote)


def apply_edits(blend: Path, edits: list, base_sheet: dict, scratch: Path, save: bool = True) -> dict:
    """{"ok": True, "applied": [...]} or {"ok": False, "error": why}; nothing is written on a rejection."""
    e, b = scratch / "edits.json", scratch / "base_sheet.json"
    e.write_text(json.dumps(edits)); b.write_text(json.dumps(base_sheet))
    out = run(blend, SCRIPTS / "apply_scene_edits.py", str(e), str(b), *([] if save else ["--no-save"]))
    line = next((l for l in out.splitlines() if l.startswith("DOLLY_EDITS ")), None)
    if not line:
        raise BlenderError(out[-3000:])
    return json.loads(line.split(" ", 1)[1])


def run_scene_job(*, reporter, store, target: str, inputs: dict, source: str, frame_step: int = 2,
                  voices: dict | None = None) -> dict:
    """The Scene sheet, Draft and thumbnail of a shot, with each character's motion check; ``voices`` ({CHAR
    collection: [{"audio", "start_frame"}]}, its approved dialogue takes): each mouth is judged against them too."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        reporter.heartbeat("Downloading the scene and what it links", progress=0.05)
        store.materialize(inputs, root)
        ws = _workspace(store, inputs, target, root)
        try:
            return _prepare(reporter, store, ws, Path(td), source, frame_step, _voices(root, voices))
        finally:
            ws.cleanup()


def _voices(root: Path, voices: dict | None) -> dict:
    """{CHAR collection: one lipcheck voice (its takes combined, from the first take's start frame)}: each take's
    loudness from its audio in the checkout. A take that can't be read is left out (the rest still count)."""
    from dolly_core import lipcheck
    from .performance import voice_loudness
    out = {}
    for coll, takes in (voices or {}).items():
        got = []
        for t in takes:
            try:
                got.append(dict(voice_loudness(root / t["audio"]), start=int(t["start_frame"]), **{"from": "audio"}))
            except Exception:
                continue
        v = lipcheck.combine(got, 24.0)              # the delivery frame rate (VISION.md): only spaces the takes
        if v:
            out[coll] = v
    return out


def _prepare(reporter, store, ws: Workspace, td: Path, source: str, frame_step: int, voices: dict | None = None) -> dict:
    blend = ws.blend
    reporter.heartbeat("Reading the scene", progress=0.15)
    sheet_path = Path(td) / "sheet.json"
    run(blend, SCRIPTS / "scene_sheet.py", str(sheet_path))
    sheet = json.loads(sheet_path.read_text())
    sheet["motion"] = motion_by_character(reporter, blend, td, sheet, voices)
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
            "cameras": len(sheet.get("cameras", [])), "characters": [c["name"] for c in sheet.get("characters", [])],
            "motion_issues": {c: m.get("issue_count", 0) for c, m in sheet["motion"].items() if not m.get("skipped")},
            "motion_kinds": _kinds(sheet["motion"])}


def _kinds(motion: dict) -> dict:
    """The shot's motion issues by kind, over all its characters (for the Board)."""
    out: dict[str, int] = {}
    for m in motion.values():
        if m.get("skipped"):
            continue
        for k, n in (m.get("issue_kinds") or {}).items():
            out[k] = out.get(k, 0) + n
    return out


def motion_by_character(reporter, blend: Path, td: Path, sheet: dict, voices: dict | None = None) -> dict:
    """The motion check (foot slide, pops, flipped knees, a dead stare, and the mouth against the character's voice
    when ``voices`` has one) of every character in the shot, over the shot's frame range: {CHAR collection:
    dolly_core.motioncheck.compact, or {"skipped": why}}. Report only."""
    from .motion import motion_check
    out = {}
    first, last = (sheet.get("frame_range") or [0, 0])[:2]
    chars = sheet.get("characters", [])
    for i, ch in enumerate(chars):
        reporter.heartbeat(f"Measuring {ch['name']}'s motion", progress=0.15 + 0.12 * (i + 1) / max(1, len(chars)))
        out[ch["collection"]] = motion_check(blend, td / f"motion_{i}", character=ch["collection"], first=int(first), last=int(last),
                                             voice=(voices or {}).get(ch["collection"]))
    return out


def run_apply_job(*, reporter, store, target: str, inputs: dict, edits: list, base_sheet: str, frame_step: int = 2,
                  voices: dict | None = None) -> dict:
    """Apply your Scene-workspace edits, then re-prepare the scene (sheet, Draft, thumbnail) for its new version, so
    the workspace refreshes at once. Django commits the new .blend as a revision."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        reporter.heartbeat("Downloading the scene", progress=0.05)
        store.materialize(inputs, root)
        blend = root / target
        old = store.put_file(blend)[0]
        res = apply_edits(blend, edits, json.loads(store.get_bytes(base_sheet)), Path(td))
        if not res["ok"]:
            return {"applied": False, "error": res["error"], "message": res["error"]}
        new = store.put_file(blend)[0]
        new_inputs = dict(inputs, **{target: new})
        reporter.heartbeat(f"Applied {len(res['applied'])} edit(s); refreshing the scene", progress=0.2)
        ws = _workspace(store, new_inputs, target, root)
        try:
            prepared = _prepare(reporter, store, ws, Path(td), scene_source(new_inputs), frame_step, _voices(root, voices))
        finally:
            ws.cleanup()
        return {"applied": True, "path": target, "old": old, "new": new, "edits": len(res["applied"]), **prepared}


def run_look(*, store, target: str, inputs: dict, edits: list, base_sheet: str | None, camera: str, frame: int,
             width: int = 960, height: int = 540) -> dict:
    """An EEVEE frame through ``camera`` at ``frame``, with pending edits applied to a throwaway copy (runs on GPU)."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "project"
        store.materialize(inputs, root)
        blend = root / target
        if edits:
            res = apply_edits(blend, edits, json.loads(store.get_bytes(base_sheet)), Path(td))
            if not res["ok"]:
                return {"ok": False, "error": res["error"]}
        ws = Workspace(root, target)
        try:
            png = ws.preview("look", view="camera", engine="EEVEE", size=(width, height), frame=frame, camera=camera)
            return {"ok": True, "png": store.put_file(png)[0]}
        finally:
            ws.cleanup()
