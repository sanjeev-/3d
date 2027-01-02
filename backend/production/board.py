"""The review board (VISION.md, "At feature scale"): every shot of every scene with its latest render, its status
and what's waiting for approval, in script order. Read-only: it starts nothing (unlike opening Scenes)."""
from __future__ import annotations

from changes.models import ChangesetItem
from dolly_core.config import store_from_env
from projects.revisions import files_at
from screenplay.services import current_import

from .models import DerivedFile, Render, Shot
from .shots import elements_of, file_of, range_hash

STATUSES = ("no_file", "needs_review", "ready", "rendered")


def _status(has_file: bool, pending: int, render) -> str:
    if not has_file:
        return "no_file"
    if pending:
        return "needs_review"
    if render and render["done"] and not render["stale"]:
        return "rendered"
    return "ready"


def board(p) -> dict:
    from dolly_core.scenes import scene_inputs, scene_source
    imp = current_import(p)
    files = files_at(p) if p.head_revision else {}
    if not imp:
        return {"script_imported": False, "scenes": [], "shots": [], "counts": {s: 0 for s in STATUSES}}
    shots = list(Shot.objects.filter(project=p).order_by("order"))
    sources = {sh.slug: scene_source(scene_inputs(files, sh.slug)) for sh in shots if file_of(sh.slug) in files}
    thumbs = {d.source_hash: d.blob for d in DerivedFile.objects.filter(project=p, kind="thumb", source_hash__in=list(sources.values()))}
    # the motion check of each shot's characters, measured when its Scene sheet was made (the job's result)
    sheets = list(DerivedFile.objects.filter(project=p, kind="sheet", source_hash__in=list(sources.values())).select_related("job"))
    motion = {d.source_hash: sum((d.job.result or {}).get("motion_issues", {}).values()) if d.job and "motion_issues" in (d.job.result or {}) else None
              for d in sheets}
    # and by kind (foot slides, slaps, toe drags, the mouth against the voice...), from sheets made since the workers
    # report them (older ones give the total only)
    kinds = {d.source_hash: (d.job.result or {}).get("motion_kinds") for d in sheets if d.job}
    pending: dict[str, int] = {}
    for it in ChangesetItem.objects.filter(changeset__project=p, state="pending", changeset__target__startswith="scenes/").select_related("changeset"):
        pending[it.changeset.target] = pending.get(it.changeset.target, 0) + 1
    renders: dict[str, list] = {}
    for r in Render.objects.filter(project=p).select_related("job").order_by("-created"):
        renders.setdefault(r.shot, []).append(r)
    from .shotnotes import current_approvals, open_notes
    approvals, notes = current_approvals(p, files), open_notes(p)
    from .dialogue import dialogue_by_shot
    spoken = dialogue_by_shot(p, store_from_env(), files)        # each shot's lines by character, recorded (one pass)
    by_scene: dict[str, list] = {}
    for sh in shots:
        by_scene.setdefault(str(sh.scene_id), []).append(sh)
    scenes, rows = [], []
    for sc in imp.scenes.prefetch_related("elements"):
        sid = str(sc.dolly_id)
        els = elements_of(sc)
        mine = by_scene.get(sid, [])
        scenes.append({"id": sid, "order": sc.order, "heading": sc.heading, "shots": len(mine)})
        for sh in mine:
            has_file = sh.slug in sources
            src = sources.get(sh.slug)
            rs = renders.get(sh.slug, [])
            # the newest finished render, preferring one of the current version (Final over Preview)
            done = [r for r in rs if r.outputs.get("mp4")]
            current = [r for r in done if r.source == src]
            best = next((r for r in current if r.quality == "final"), None) or (current[0] if current else None) or (done[0] if done else None)
            running = next((r for r in rs if r.job and r.job.status in ("queued", "running", "stuck")), None)
            render = best and {"id": best.id, "quality": best.quality, "poster": best.outputs.get("poster"), "mp4": best.outputs.get("mp4"),
                               "stale": best.source != src, "done": True, "created": best.created}
            n = pending.get(f"scenes/{sh.slug}", 0)
            in_range = sh.end < len(els)
            lines = sum(1 for e in els[sh.start:sh.end + 1] if e["type"] == "dialogue")
            rows.append({
                "slug": sh.slug, "scene": sid, "scene_order": sc.order, "order": sh.order, "title": sh.title, "size": sh.size,
                "characters": sh.characters, "frames": sh.frames, "approved": sh.status == "approved", "has_file": has_file,
                "script_changed": not in_range or range_hash(els, sh.start, sh.end) != sh.text_hash,
                "thumb": thumbs.get(src) if src else None, "render": render, "rendering": bool(running),
                "pending": n, "status": _status(has_file, n, render),
                "notes_open": notes.get(sh.slug, 0),
                "motion_issues": motion.get(src) if src else None,
                "motion_kinds": (kinds.get(src) or None) if src else None,
                # its lines in the script, how many have a recorded take and how many of those are lip synced or
                # still to lip sync (None: the shot has no dialogue)
                "dialogue": {"lines": lines, "by_character": spoken.get(sh.slug, {}),
                             **{k: min(sum(c[k] for c in spoken.get(sh.slug, {}).values()), lines)
                                for k in ("recorded", "lip_synced", "to_lip_sync", "off_voice")}} if lines else None,
                "signed_off": ({"by": a.approved_by.username if a.approved_by else None, "at": a.approved_at}
                               if (a := approvals.get(sh.slug)) else None),
            })
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    counts["notes_open"] = sum(r["notes_open"] for r in rows)
    counts["signed_off"] = sum(1 for r in rows if r["signed_off"])
    counts["motion_issues"] = sum(r["motion_issues"] or 0 for r in rows)
    by_kind: dict[str, int] = {}
    for r in rows:
        for k, n in (r["motion_kinds"] or {}).items():
            by_kind[k] = by_kind.get(k, 0) + n
    counts["motion_kinds"] = by_kind
    counts["lines"] = sum(r["dialogue"]["lines"] for r in rows if r["dialogue"])
    counts["lines_recorded"] = sum(r["dialogue"]["recorded"] for r in rows if r["dialogue"])
    counts["lines_lip_synced"] = sum(r["dialogue"]["lip_synced"] for r in rows if r["dialogue"])
    counts["lines_off_voice"] = sum(r["dialogue"]["off_voice"] for r in rows if r["dialogue"])
    return {"script_imported": True, "scenes": scenes, "shots": rows, "counts": counts}
