"""What's waiting for the filmmaker, across the project (VISION.md: "Dolly proposes, the filmmaker approves" and, at
feature scale, "what's waiting for approval", "so nothing slips"): every proposal Dolly has made and not had an answer
to, from data Dolly already keeps. Read-only: each row links to where it's decided, and a proposed dialogue start frame,
a scene's proposed shots and each character or set the script needs also carry ``approve``: the request that decides it right from the list (the same endpoint
as the Performance panel or the shot editor, refused there when the proposal changed) and what it writes.

- changes: proposed changes (agent work, Latest versions, applied takes) not yet approved or rejected, by target;
- rounds: a finished fix-round run with rounds still pending, as one decision (its best round, with Approve);
- script: characters and sets the script needs that aren't in the project, not dismissed (each with Approve);
- shots: proposed shots (from the script's cuts) not yet approved, by scene;
- notes: open shot notes, by shot;
- dialogue: a proposed start frame for a take that doesn't fit its shot (timing.propose_start).
"""
from __future__ import annotations

from changes.models import ChangesetItem
from dolly_core.config import store_from_env
from projects.revisions import files_at
from screenplay.services import current_import

from .models import DismissedProposal, Shot, ShotNote

KIND_ORDER = ("rounds", "changes", "dialogue", "shots", "script", "notes")


def _changes(p) -> list[dict]:
    by: dict[str, dict] = {}
    for it in (ChangesetItem.objects.filter(changeset__project=p, state=ChangesetItem.State.PENDING)
               .exclude(changeset__job__type="character.rounds")            # fix rounds: one row per run (_rounds)
               .select_related("changeset").order_by("-changeset__created", "-id")):
        t = it.changeset.target or it.path
        row = by.setdefault(t, {"kind": "changes", "target": t, "count": 0, "at": it.changeset.created,
                                "what": (it.summary or it.changeset.summary or it.path).split("\n")[0][:160]})
        row["count"] += 1
    return [dict(r, text=f"{r['count']} change{'s' if r['count'] != 1 else ''} to review on {r['target']}") for r in by.values()]


def _rounds(p, files) -> list[dict]:
    """Each fix-round run with rounds still to decide: one row, its best round (by focus score) with Approve, unless
    the file changed since the rounds were made from it (then approving would conflict: decide on the Review page)."""
    from jobs.models import Job
    from .review import name_of, rounds_brief
    out = []
    for j in (Job.objects.filter(project=p, type="character.rounds", changeset__items__state=ChangesetItem.State.PENDING)
              .exclude(status__in=["queued", "running", "stuck"]).distinct().order_by("-created")):   # still going: not yet
        b = rounds_brief(j, files)
        if not b["pending"]:
            continue
        name = name_of(b["target"])
        stopped = "failed" if j.status == Job.Status.FAILED else f"stopped: {b['stopped_text'] or (b['stopped'] or 'done').replace('_', ' ')}"
        best = b["best"]
        what = [stopped[0].upper() + stopped[1:]]
        if best:
            what.append(f"best round {best['round']}: focus {best['score']:.1f}"
                        + (f" (from {b['start_score']:.1f})" if b["start_score"] is not None else ""))
        row = {"kind": "rounds", "target": b["target"], "count": 1, "at": j.finished or j.created, "review": best and best["review"],
               "text": f"Fix rounds on {name}: {b['pending']} round{'s' if b['pending'] != 1 else ''} to decide",
               "what": " · ".join(what)}
        if best and best["state"] == ChangesetItem.State.PENDING and not best["stale"]:
            row["approve"] = {"path": f"/changeset-items/{best['item']}/approve/", "method": "POST", "json": {},
                              "label": f"Approve round {best['round']}",
                              "writes": f"{best['path']} becomes round {best['round']}'s version, as a new revision; the run's "
                                        f"other rounds conflict. Open the review to compare the rounds first."}
        elif best and best["stale"]:
            row["what"] += " · the file has changed since: decide on the Review page"
        out.append(row)
    return out


def _script(p, store, files) -> list[dict]:
    imp = current_import(p)
    if not imp:
        return []
    from screenplay.views import import_payload
    from .proposals import display_name, proposals_for
    from .services import catalog
    payload = import_payload(imp)
    out = []
    for kind, area, word in (("character", "characters", "character"), ("setting", "sets", "set")):
        dismissed = set(DismissedProposal.objects.filter(project=p, kind=kind).values_list("key", flat=True))
        props = [x for x in proposals_for(kind, catalog(p, kind, store, files), payload) if x["key"] not in dismissed]
        if props:
            names = [display_name(kind, x["name"]) for x in props]
            out.append({"kind": "script", "target": area, "count": len(props), "at": imp.created, "names": names,
                        "text": f"The script needs {len(props)} {word}{'s' if len(props) != 1 else ''} not in the project",
                        "what": ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else ""),
                        "proposals": [_proposal(p, kind, area, word, x, n) for x, n in zip(props, names)]})
    return out


def _proposal(p, kind: str, area: str, word: str, prop: dict, name: str) -> dict:
    """One character or set the script needs, with the Characters or Sets page's Approve (spec only)."""
    from django.utils.text import slugify
    from .services import AREAS, SPEC
    scenes = sorted({int(n) + 1 for n in prop.get("scenes") or []})            # 1-based, as the pages show them
    where = (f"scene {scenes[0]}" if len(scenes) == 1 else f"scenes {', '.join(map(str, scenes[:5]))}"
             + (f" and {len(scenes) - 5} more" if len(scenes) > 5 else "")) if scenes else ""
    quote = next((q.get("text", "") for q in prop.get("quotes") or [] if q.get("text")), "")
    return {"key": prop["key"], "name": name, "scenes": scenes, "quote": quote[:200],
            "approve": {"path": f"/projects/{p.slug}/{area}/proposals/{prop['key']}/approve/", "method": "POST", "json": {},
                        "label": f"Approve {name}",
                        "writes": f"Writes {AREAS[kind]}/{slugify(name)}/{SPEC[kind]}: the {word}'s name and the script's own "
                                  f"words{f' ({where})' if where else ''}. No .blend is made."}}


def _shots(p) -> list[dict]:
    imp = current_import(p)
    headings = {str(s.dolly_id): (s.order, s.heading) for s in imp.scenes.all()} if imp else {}
    by: dict[str, list[str]] = {}
    for sh in Shot.objects.filter(project=p, status=Shot.Status.PROPOSED).order_by("order"):
        by.setdefault(str(sh.scene_id), []).append(sh.slug)
    from .shots import breakdown_version
    scenes = {str(s.dolly_id): s for s in imp.scenes.all()} if imp else {}
    out = []
    for sid, slugs in sorted(by.items(), key=lambda kv: headings.get(kv[0], (9999, ""))[0]):
        order, heading = headings.get(sid, (None, ""))
        n = len(slugs)
        row = {"kind": "shots", "target": f"scenes/script/{sid}", "count": n, "at": None, "shots": slugs,
               "text": f"{n} proposed shot{'s' if n != 1 else ''} to approve" + (f" in scene {order + 1}" if order is not None else ""),
               "what": heading or ", ".join(slugs)}
        if sid in scenes:
            row["approve"] = {"path": f"/projects/{p.slug}/script-scenes/{sid}/shots/", "method": "PUT",
                              "json": {"approve": True, "as_proposed": breakdown_version(p, scenes[sid])},
                              "label": "Approve shot list",
                              "writes": f"Marks the scene's shot list approved as proposed ({', '.join(slugs)}), so each "
                                        f"shot's file can be made. No file is created."}
        out.append(row)
    return out


def _notes(p) -> list[dict]:
    by: dict[str, list] = {}
    for n in ShotNote.objects.filter(project=p, resolved_at__isnull=True).order_by("-created"):
        by.setdefault(n.shot, []).append(n)
    return [{"kind": "notes", "target": f"scenes/{shot}", "count": len(ns), "at": ns[0].created,
             "text": f"{len(ns)} open note{'s' if len(ns) != 1 else ''} on {shot}", "what": ns[0].text[:160]}
            for shot, ns in by.items()]


def _dialogue(p, store, files) -> list[dict]:
    from .performance import read
    from .timing import current_sheet, propose_start
    out = []
    for path in sorted(files):
        if not (path.startswith("scenes/") and path.endswith("/performance.json")):
            continue
        shot = path.split("/")[1]
        items = [it for it in read(p, shot, files)["items"] if it.get("kind") == "audio" and it.get("transcript")]
        if not items:
            continue
        sheet = current_sheet(p, store, files, shot)
        for it in items:
            prop = propose_start(it, sheet)
            if prop:
                name = it.get("name", "")
                writes = f"Writes start frame {prop['start_frame']} (was {prop['from']}) to {name} in {shot}'s performance, as a new revision."
                if it.get("applied"):
                    writes += " Its applied lip sync stays where it is until you apply it again."
                out.append({"kind": "dialogue", "target": f"scenes/{shot}", "count": 1, "at": None,
                            "text": f"{it.get('character_name') or 'A character'}'s take {name} in {shot}: a start frame that fits",
                            "what": prop["message"],
                            "approve": {"path": f"/projects/{p.slug}/shots/{shot}/performance/{it['id']}/start/", "method": "POST",
                                        "json": {"start_frame": prop["start_frame"]},
                                        "label": f"Start at frame {prop['start_frame']}", "writes": writes}})
    return out


def waiting(p) -> dict:
    store = store_from_env()
    files = files_at(p) if p.head_revision else {}
    rows = _rounds(p, files) + _changes(p) + _dialogue(p, store, files) + _shots(p) + _script(p, store, files) + _notes(p)
    counts = {k: sum(r["count"] for r in rows if r["kind"] == k) for k in KIND_ORDER}
    return {"rows": rows, "counts": counts, "total": sum(counts.values())}
