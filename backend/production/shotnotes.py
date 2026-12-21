"""Shot notes and approvals (VISION.md, "At feature scale": shot-level notes and approvals, so nothing slips).

A note is open until someone resolves it (and can be reopened). An approval records who approved which version of the
shot file; it holds only while the file is still that version, so any change to the shot clears it without anyone
having to remember to."""
from __future__ import annotations

from django.utils import timezone

from projects.revisions import files_at

from .models import ShotApproval, ShotNote
from .shots import file_of


def note_dict(n: ShotNote) -> dict:
    return {"id": n.id, "shot": n.shot, "text": n.text, "author": n.author.username if n.author else None, "created": n.created,
            "resolved": n.resolved_at is not None, "resolved_by": n.resolved_by.username if n.resolved_by else None,
            "resolved_at": n.resolved_at}


def approval_dict(a: ShotApproval | None, current: str | None) -> dict | None:
    if a is None:
        return None
    return {"id": a.id, "by": a.approved_by.username if a.approved_by else None, "at": a.approved_at, "revision": a.revision,
            "blend_hash": a.blend_hash, "current": a.blend_hash == current and a.withdrawn_at is None,
            "withdrawn_at": a.withdrawn_at}


def current_approvals(project, files: dict | None = None) -> dict[str, ShotApproval]:
    """shot slug -> its approval that still holds (not withdrawn, and the shot file is still that version)."""
    files = files if files is not None else (files_at(project) if project.head_revision else {})
    out = {}
    for a in ShotApproval.objects.filter(project=project, withdrawn_at__isnull=True).select_related("approved_by"):
        if files.get(file_of(a.shot)) == a.blend_hash and a.shot not in out:
            out[a.shot] = a
    return out


def open_notes(project) -> dict[str, int]:
    out: dict[str, int] = {}
    for shot in ShotNote.objects.filter(project=project, resolved_at__isnull=True).values_list("shot", flat=True):
        out[shot] = out.get(shot, 0) + 1
    return out


def payload(project, shot: str) -> dict:
    files = files_at(project) if project.head_revision else {}
    current = files.get(file_of(shot))
    history = list(ShotApproval.objects.filter(project=project, shot=shot).select_related("approved_by")[:10])
    holds = next((a for a in history if a.withdrawn_at is None and a.blend_hash == current), None)
    notes = [note_dict(n) for n in ShotNote.objects.filter(project=project, shot=shot).select_related("author", "resolved_by")]
    notes.sort(key=lambda n: (n["resolved"], n["created"]))                 # open first, oldest first
    last = history[0] if history else None
    return {"shot": shot, "has_file": current is not None, "notes": notes, "open": sum(1 for n in notes if not n["resolved"]),
            "approval": approval_dict(holds, current),
            # the latest approval that no longer holds, so the page can say "approved earlier; the shot changed since"
            "cleared": approval_dict(last, current) if last and last is not holds and last.withdrawn_at is None else None}


def approve(project, shot: str, user) -> ShotApproval:
    project.refresh_from_db()
    current = (files_at(project) if project.head_revision else {}).get(file_of(shot))
    if current is None:
        raise ValueError(f"{shot} has no shot file to approve.")
    a = ShotApproval.objects.filter(project=project, shot=shot, blend_hash=current, withdrawn_at__isnull=True).first()
    return a or ShotApproval.objects.create(project=project, shot=shot, blend_hash=current, revision=project.head_revision,
                                            approved_by=user)


def withdraw(project, shot: str) -> int:
    return ShotApproval.objects.filter(project=project, shot=shot, withdrawn_at__isnull=True).update(withdrawn_at=timezone.now())
