"""Character review: render, AI review, approve, and fix (VISION.md: the realism standard; base models first)."""
from __future__ import annotations

import json

from django.utils import timezone

from dolly_core.config import store_from_env
from projects.revisions import commit, files_at

from .models import Review


def blend_of(target: str) -> str:
    if target.startswith("style/base/"):
        return target + ".blend"
    area, slug = target.split("/", 1)
    return f"{area}/{slug}/{slug}.blend"


def inputs_for_target(files: dict, target: str) -> dict:
    from .services import inputs_for
    if target.startswith("style/base/"):
        return {p: h for p, h in files.items() if p.startswith("style/")}
    return inputs_for(files, "character", target.split("/", 1)[1])


def refs_for(files: dict, target: str) -> list[str]:
    """Reference images: the character's own (characters/<slug>/refs/) first, then the style's."""
    own = f"{target}/refs/" if target.startswith("characters/") else None
    imgs = lambda prefix: [h for p, h in sorted(files.items()) if p.startswith(prefix) and p.lower().endswith((".png", ".jpg", ".jpeg"))]
    return (imgs(own) if own else []) + imgs("style/refs/")


def name_of(target: str) -> str:
    return target.rsplit("/", 1)[1].replace("_", " ").title() + (" (base model)" if target.startswith("style/base/") else "")


def on_render_done(job, data: dict) -> None:
    from jobs.services import start_job
    r = Review.objects.filter(render_job=job).first()
    if r is None:
        return
    r.renders = data
    r.save(update_fields=["renders"])
    images = {"turntable": data.get("stills", {}).get("turntable", []), "walk": data.get("stills", {}).get("walk", []),
              "talk": data.get("stills", {}).get("talk", []), "expressions": data.get("expressions", {})}
    files = files_at(job.project)
    ai = start_job(job.project, "review.ai", user=job.created_by, target=r.target,
                   params={"review": r.id, "images": images, "refs": refs_for(files, r.target), "name": name_of(r.target),
                           "notes": r.notes})
    r.ai_job = ai
    r.save(update_fields=["ai_job"])


def on_ai_done(job, data: dict) -> None:
    Review.objects.filter(ai_job=job).update(ai=data)


def approve(review: Review, user) -> int:
    """Record this version as the approved look: in style.json (base models) or character.json (characters)."""
    store = store_from_env()
    p = review.project
    p.refresh_from_db()
    files = files_at(p)
    if files.get(blend_of(review.target)) != review.blend_hash:
        raise ValueError("The file changed since this review; review the current version before approving it.")
    if review.target.startswith("style/base/"):
        path, key = "style/style.json", review.target.rsplit("/", 1)[1]
        data = json.loads(store.get_bytes(files[path])) if path in files else {}
        data.setdefault("approved_bases", {})[key] = {"hash": review.blend_hash, "review": review.id, "by": user.username,
                                                     "at": timezone.now().isoformat()}
    else:
        slug = review.target.split("/", 1)[1]
        path = f"characters/{slug}/character.json"
        data = json.loads(store.get_bytes(files[path])) if path in files else {"name": slug.title(), "aliases": []}
        data["approved_look"] = {"hash": review.blend_hash, "review": review.id, "by": user.username, "at": timezone.now().isoformat()}
    new = dict(files, **{path: store.put_bytes((json.dumps(data, indent=2) + "\n").encode())})
    rev = commit(p, new, f"Approve the look of {name_of(review.target)}", user.username, expected_parent=p.head_revision, store=store)
    review.approved_by, review.approved_at = user, timezone.now()
    review.save(update_fields=["approved_by", "approved_at"])
    return rev.number


FIX = """Fix these issues the realism review found in this {kind}, and nothing else. They are craft fixes (the
filmmaker chose them); don't change the character's design, costume or anything not listed. Verify each fix with a
render, and summarise exactly what you changed per issue (and anything you couldn't do well with the tools).

{issues}
{extra}"""


def fix_instructions(review: Review, picks: list[int], extra: str = "") -> str:
    issues = [review.ai["issues"][i] for i in picks if 0 <= i < len(review.ai.get("issues", []))]
    if not issues:
        raise ValueError("Choose at least one issue to fix.")
    lines = "\n".join(f"{n}. [{i['aspect']}, {i['severity']}] {i['what']} (where: {i['where']}). Fix: {i['fix']}" for n, i in enumerate(issues, 1))
    return FIX.format(kind="base model" if review.target.startswith("style/") else "character", issues=lines,
                      extra=f"The filmmaker adds: {extra}" if extra.strip() else "")
