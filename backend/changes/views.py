from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from accounts.models import orgs_for
from dolly_core.config import store_from_env
from screenplay.views import project_for
from .models import Changeset, ChangesetItem
from .services import decide


def item_payload(i: ChangesetItem) -> dict:
    return {"id": i.id, "path": i.path, "summary": i.summary, "steps": i.steps, "state": i.state,
            "preview_before": i.preview_before, "preview_after": i.preview_after, "old_hash": i.old_hash,
            "motion_before": i.motion_before, "motion_after": i.motion_after, "checks": i.checks or {},
            "motion_tests": i.motion_tests or {},
            "motion_state": ("" if not i.motion_job else "ready" if i.motion_after else
                             "failed" if i.motion_job.status == "failed" else
                             "none" if i.motion_job.status == "done" else "rendering"),
            "new_hash": i.new_hash, "decided_by": i.decided_by.username if i.decided_by else None,
            "decided_at": i.decided_at, "applied_revision": i.applied_revision, "review": _item_review(i)}


def _item_review(i: ChangesetItem):
    """The automatic review of this proposed version (production.review.start_proposal_review), if any."""
    from production.review import compare, issue_changes
    from production.views import review_dict
    r = next(iter(sorted(i.reviews.all(), key=lambda r: r.created, reverse=True)), None)
    if r is None:
        return None
    d = review_dict(r)
    return {"id": r.id, "state": d["state"], "message": d["message"], "error": d["error"], "fix_of": r.fix_of_id,
            "target": r.target, "issues": issue_changes(r), **compare(r)}


def changeset_payload(cs: Changeset) -> dict:
    return {"id": cs.id, "project": cs.project_id, "job": cs.job_id, "target": cs.target, "summary": cs.summary,
            "status": cs.status, "base_revision": cs.base_revision, "created": cs.created,
            "items": [item_payload(i) for i in cs.items.all()]}


@api_view(["GET"])
def project_changesets(request, slug):
    p = project_for(request, slug)
    qs = p.changesets.prefetch_related("items", "items__reviews__render_job", "items__reviews__ai_job", "items__reviews__fix_of")
    if st := request.query_params.get("status"):
        qs = qs.filter(status=st)
    if target := request.query_params.get("target"):
        qs = qs.filter(target=target)
    if job := request.query_params.get("job"):
        qs = qs.filter(job_id=job)
    return Response([changeset_payload(cs) for cs in qs[:50]])


@api_view(["POST"])
def decide_item(request, item_id, decision):
    item = get_object_or_404(ChangesetItem.objects.filter(changeset__project__org__in=orgs_for(request.user)), pk=item_id)
    if decision not in ("approve", "reject"):
        return Response(status=status.HTTP_404_NOT_FOUND)
    item = decide(item, decision == "approve", request.user, store_from_env())
    return Response(changeset_payload(item.changeset))
