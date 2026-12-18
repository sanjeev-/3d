"""Save to Scrivener: write approved script-doctor fixes into the .scriv (DOLLY.md section 7.6).

Only the fixed paragraphs change: each is spliced from its own \\pard to its break, every other byte of the document
stays identical (checked by re-parsing), and the document's SHA-1 in Files/Data/docs.checksum is updated. The new
files become a project revision (the previous revision keeps the pre-save copy). If you've set the project's
Scrivener path, the same bytes are written into that .scriv too, but only when Scrivener doesn't have it open
(Files/user.lock) and the documents there are still exactly what Dolly imported; otherwise nothing is written and
you're told why.
"""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from django.db import transaction

from dolly_core.screenplay import rtf
from projects.revisions import commit, files_at

from .models import ScriptFix
from .services import SOURCE_ROOT, current_import, import_from_project


class SaveError(Exception):
    pass


def _doc_path(pkg: str, doc: str) -> str:
    return f"{pkg}/Files/Data/{doc}/content.rtf"


def _with_checksums(text: str, updates: dict[str, str]) -> str:
    """docs.checksum lines are '<doc>/content.rtf=<sha1>'."""
    lines, seen = [], set()
    for line in text.splitlines():
        key = line.split("=", 1)[0]
        if key in updates:
            lines.append(f"{key}={updates[key]}"); seen.add(key)
        else:
            lines.append(line)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in seen]
    return "\n".join(lines) + ("\n" if text.endswith("\n") or not text else "")


def apply_fixes(raw: bytes, fixes: list[ScriptFix]) -> bytes:
    """Splice fixes into one content.rtf. Raises SaveError if a fixed paragraph isn't what it was at approval, or if
    anything other than the fixed paragraphs would change."""
    text = raw.decode("latin-1")                                # RTF is 7-bit; latin-1 keeps offsets 1:1
    before = rtf.elements(text)
    by_start = {e["start"]: e for e in before}
    for f in fixes:
        e = by_start.get(f.source["start"])
        if e is None or e["text"] != f.before_text:
            raise SaveError(f"“{f.before_text[:60]}” isn't where it was in Scrivener's file any more. Import the script again.")
    for f in sorted(fixes, key=lambda f: f.source["start"], reverse=True):
        e = by_start[f.source["start"]]
        text = rtf.splice_element(text, e, f.after_type, f.after_text)
    after = rtf.elements(text)
    fixed = {f.source["start"] for f in fixes}
    want = [((f.after_type, f.after_text) if e["start"] in fixed and (f := next(x for x in fixes if x.source["start"] == e["start"]))
             else (e["type"], e["text"])) for e in before]
    if [(e["type"], e["text"]) for e in after] != want:
        raise SaveError("Writing the fixes would change other lines of the script, so nothing was saved.")
    return text.encode("latin-1")


@transaction.atomic
def save(project, store, user=None) -> dict:
    fixes = list(ScriptFix.objects.select_for_update().filter(project=project, status=ScriptFix.Status.APPROVED))
    if not fixes:
        raise SaveError("There are no approved fixes to save.")
    imp = current_import(project)
    if imp is None or imp.origin not in ("project", "upload"):
        raise SaveError("Import the script first.")
    project.refresh_from_db()
    files = files_at(project)
    pkg = SOURCE_ROOT + imp.source
    if not any(p.startswith(pkg + "/") for p in files):
        raise SaveError(f"{imp.source} isn't in the project's files.")
    by_doc: dict[str, list[ScriptFix]] = {}
    for f in fixes:
        if not f.source:
            raise SaveError("A fix has no location in Scrivener's file; import the script again.")
        by_doc.setdefault(f.source["doc"], []).append(f)

    old_bytes, new_bytes = {}, {}
    for doc, fs in by_doc.items():
        path = _doc_path(pkg, doc)
        if path not in files:
            raise SaveError(f"Scrivener document {doc} is missing from the project's files.")
        old_bytes[doc] = store.get_bytes(files[path])
        new_bytes[doc] = apply_fixes(old_bytes[doc], fs)
    sums = {f"{doc}/content.rtf": hashlib.sha1(b).hexdigest() for doc, b in new_bytes.items()}
    checksum_path = f"{pkg}/Files/Data/docs.checksum"
    old_checksum = store.get_bytes(files[checksum_path]).decode() if checksum_path in files else ""
    new_checksum = _with_checksums(old_checksum, sums).encode()

    # the local .scriv first: if it can't be written safely, nothing is written anywhere
    local = None
    if project.scrivener_path:
        local = Path(project.scrivener_path)
        if not (local / "Files" / "Data").is_dir():
            raise SaveError(f"{local} isn't a Scrivener project (no Files/Data).")
        if (local / "Files" / "user.lock").exists():
            raise SaveError("Scrivener has this project open. Close it in Scrivener, then save again.")
        for doc in new_bytes:
            p = local / "Files" / "Data" / doc / "content.rtf"
            if not p.exists() or p.read_bytes() != old_bytes[doc]:
                raise SaveError("The script in Scrivener has changes Dolly hasn't imported yet. Import it first, then "
                                "save (your approved fixes are kept if their lines didn't change).")

    updates = {}
    with tempfile.TemporaryDirectory() as td:
        for doc, b in new_bytes.items():
            f = Path(td) / f"{doc}.rtf"; f.write_bytes(b)
            updates[_doc_path(pkg, doc)] = store.put_file(f)[0]
        updates[checksum_path] = store.put_bytes(new_checksum)
    who = getattr(user, "username", None) or "dolly"
    rev = commit(project, dict(files, **updates), f"Save to Scrivener: {len(fixes)} formatting fix(es)", who,
                 expected_parent=project.head_revision, store=store, meta={"script_fixes": [f.id for f in fixes]})
    if local is not None:
        for doc, b in new_bytes.items():
            (local / "Files" / "Data" / doc / "content.rtf").write_bytes(b)
        (local / "Files" / "Data" / "docs.checksum").write_bytes(new_checksum)
    ScriptFix.objects.filter(pk__in=[f.pk for f in fixes]).update(status=ScriptFix.Status.SAVED, saved_revision=rev.number)
    project.refresh_from_db()
    new_imp = import_from_project(project, store, user, package=pkg)     # Dolly's script now shows the saved text
    return {"revision": rev.number, "fixes": len(fixes), "documents": len(new_bytes), "local": str(local) if local else None,
            "import": new_imp.id}
