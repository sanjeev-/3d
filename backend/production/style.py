"""A project's style (DOLLY.md section 5.2, Style): base models, palette, look and environment rules, reference images
and the written guide every agent job reads. All of it is project files under style/, so it is versioned like
everything else:

    style/style.json        {"name", "cloned_from": {"project", "revision"}?, "palette": [{"name", "hex"}],
                             "rules": {"look", "lighting", "materials", "clutter"},   (your words, never Dolly's)
                             "settings": {"animate_on_twos", "variable_line_thickness"}}   (switches, default off)
    style/guide.md          the written style guide
    style/base/<type>.blend base models (e.g. adult, child); characters copy one, never link it
    style/refs/<name>       reference images
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from dolly_core.config import store_from_env
from projects.revisions import commit, files_at

STYLE_JSON, GUIDE = "style/style.json", "style/guide.md"
RULES = ("look", "lighting", "materials", "clutter")
RULE_LABELS = {"look": "Look", "lighting": "Lighting", "materials": "Materials", "clutter": "Level of detail and clutter"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
# VISION.md "The look": style switches, all off by default. animate_on_twos is also the Render checkbox's default.
SETTINGS = {"animate_on_twos": False, "variable_line_thickness": False}
SETTING_LABELS = {"animate_on_twos": "Animate on twos (hold every drawing for two frames)",
                  "variable_line_thickness": "Variable line thickness (outlines thicken and thin like an inked line)"}


def settings_of(style: dict) -> dict:
    got = style.get("settings") if isinstance(style.get("settings"), dict) else {}
    return {k: bool(got.get(k, v)) for k, v in SETTINGS.items()}


def _files(project):
    return files_at(project) if project.head_revision else {}


def read(project, store, files=None) -> dict:
    files = files if files is not None else _files(project)
    style = json.loads(store.get_bytes(files[STYLE_JSON])) if STYLE_JSON in files else {}
    guide = store.get_bytes(files[GUIDE]).decode("utf-8", "replace") if GUIDE in files else ""
    bases = [{"type": p[len("style/base/"):-len(".blend")], "path": p, "hash": h}
             for p, h in sorted(files.items()) if p.startswith("style/base/") and p.endswith(".blend") and p.count("/") == 2]
    refs = [{"name": p[len("style/refs/"):], "path": p, "hash": h} for p, h in sorted(files.items()) if p.startswith("style/refs/")]
    return {"style": {"name": style.get("name", ""), "cloned_from": style.get("cloned_from"),
                      "palette": style.get("palette", []), "rules": {k: style.get("rules", {}).get(k, "") for k in RULES},
                      "settings": settings_of(style)},
            "guide": guide, "base_models": bases, "refs": refs}


def clean_style(data: dict, old: dict) -> dict:
    out = dict(old)
    if "name" in data:
        out["name"] = str(data["name"])[:200]
    if "palette" in data:
        pal = []
        for sw in data["palette"][:64]:
            if not isinstance(sw, dict) or not HEX.match(str(sw.get("hex", ""))):
                raise ValueError("Each palette colour needs a hex value like #A1B2C3.")
            pal.append({"name": str(sw.get("name", ""))[:80], "hex": sw["hex"].upper()})
        out["palette"] = pal
    if "rules" in data:
        out["rules"] = {k: str(data["rules"].get(k, ""))[:4000] for k in RULES}
    if "settings" in data:
        new = data["settings"]
        if not isinstance(new, dict) or any(k not in SETTINGS or not isinstance(v, bool) for k, v in new.items()):
            raise ValueError("Style settings are animate_on_twos and variable_line_thickness, each true or false.")
        out["settings"] = {**settings_of(old), **new}
    return out


def save(project, store, user, *, style: dict | None = None, guide: str | None = None, put: dict | None = None,
         remove: list[str] = (), message: str = "Style") -> int:
    """One revision for a style change. ``put``: {project path: blob hash}."""
    files = _files(project)
    new = dict(files)
    if style is not None:
        current = json.loads(store.get_bytes(files[STYLE_JSON])) if STYLE_JSON in files else {}
        new[STYLE_JSON] = store.put_bytes((json.dumps(clean_style(style, current), indent=2) + "\n").encode())
    if guide is not None:
        new[GUIDE] = store.put_bytes(guide.encode())
    new.update(put or {})
    for p in remove:
        new.pop(p, None)
    if new == files:
        return project.head_revision
    rev = commit(project, new, message, getattr(user, "username", None) or "dolly", expected_parent=project.head_revision, store=store)
    return rev.number


def put_upload(store, data) -> str:
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "upload"
        with open(f, "wb") as out:
            for chunk in data.chunks():
                out.write(chunk)
        return store.put_file(f)[0]


def clone(project, source, store, user) -> int:
    """Deep copy of another project's style (its style/ files at head), recording where it came from."""
    src = _files(source)
    files = _files(project)
    style_files = {p: h for p, h in src.items() if p.startswith("style/")}
    if not style_files:
        raise ValueError(f"{source.title} has no style yet.")
    new = {p: h for p, h in files.items() if not p.startswith("style/")}
    new.update(style_files)
    meta = json.loads(store.get_bytes(src[STYLE_JSON])) if STYLE_JSON in src else {}
    meta["cloned_from"] = {"project": source.slug, "title": source.title, "revision": source.head_revision}
    new[STYLE_JSON] = store.put_bytes((json.dumps(meta, indent=2) + "\n").encode())
    rev = commit(project, new, f"Clone style from {source.title} @ rev {source.head_revision}",
                 getattr(user, "username", None) or "dolly", expected_parent=project.head_revision, store=store)
    return rev.number


def agent_guide(files: dict, store) -> str:
    """What agents read: the written guide, then your rules and palette (verbatim)."""
    if store is None:
        return ""
    d = read(None, store, files) if files else {"guide": "", "style": {"rules": {}, "palette": []}}
    parts = [d["guide"].strip()] if d["guide"].strip() else []
    rules = [f"- {RULE_LABELS[k]}: {v.strip()}" for k, v in d["style"]["rules"].items() if v.strip()]
    if rules:
        parts.append("Rules:\n" + "\n".join(rules))
    if d["style"]["palette"]:
        parts.append("Palette: " + ", ".join(f"{s['name'] or 'colour'} {s['hex']}" for s in d["style"]["palette"]))
    on = [SETTING_LABELS[k] for k, v in d["style"].get("settings", {}).items() if v]
    if on:
        parts.append("Style settings that are on: " + "; ".join(on))
    return "\n\n".join(parts)


def commit_from_base(job, data: dict) -> None:
    """The from-base job finished: commit the character's .blend and its character.json (recording the base version),
    unless someone gave the character a file meanwhile."""
    from django.db import transaction
    from jobs.models import Job
    from jobs.services import start_job
    project = job.project
    project.refresh_from_db()
    files = _files(project)
    slug = job.target.split("/", 1)[1]
    spec_path = f"characters/{slug}/character.json"
    if data["path"] in files:
        job.status, job.error = Job.Status.FAILED, f"{data['path']} already exists; nothing was changed."
        return
    store = store_from_env()
    spec = json.loads(store.get_bytes(files[spec_path])) if spec_path in files else {"name": job.params.get("name") or slug, "aliases": []}
    spec["base"] = {"type": job.params["base"], "path": data["base"], "hash": data["base_hash"], "revision": project.head_revision}
    new = dict(files, **{data["path"]: data["new"], spec_path: store.put_bytes((json.dumps(spec, indent=2) + "\n").encode())})
    who = job.created_by.username if job.created_by else "dolly"
    rev = commit(project, new, f"Create {spec['name']} from base {job.params['base']}", who,
                 expected_parent=project.head_revision, store=store)
    data["revision"] = rev.number
    user = job.created_by
    transaction.on_commit(lambda: _quiet(start_job, project, user, f"characters/{slug}"))


def _quiet(start_job, project, user, target):
    try:
        start_job(project, "derive.preview", user=user, target=target)
    except ValueError:
        pass
