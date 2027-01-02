"""The review board: every shot with its latest render, status and pending approvals; read-only."""
import pytest

from changes.models import Changeset, ChangesetItem
from dolly_core.scenes import scene_inputs, scene_source
from jobs.models import Job
from production.models import Render
from projects.revisions import files_at

from .test_production import SCRIV, setup, spawned, store  # noqa: F401  (fixtures)
from .test_shots import scene1  # noqa: F401

pytestmark = pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")


def test_board_lists_every_shot_with_status_and_renders(scene1, store):
    c, p, sid = scene1
    c.post(f"/api/projects/poc/script-scenes/{sid}/shots/propose/", {"via": "rules"}, format="json")
    jobs = Job.objects.count()
    b = c.get("/api/projects/poc/board/").json()
    assert Job.objects.count() == jobs                                   # the board starts nothing
    assert b["script_imported"] and b["scenes"][0]["id"] == sid and b["scenes"][0]["shots"] == len([r for r in b["shots"] if r["scene"] == sid])
    sh010 = next(r for r in b["shots"] if r["slug"] == "sh010")
    assert sh010["has_file"] and sh010["status"] == "ready" and sh010["render"] is None
    assert {r["status"] for r in b["shots"] if r["slug"] != "sh010"} == {"no_file"}
    assert b["counts"]["ready"] == 1 and b["counts"]["no_file"] == len(b["shots"]) - 1
    assert [r["order"] for r in b["shots"]] == sorted(r["order"] for r in b["shots"])
    # an old render of another version: shown, but out of date, so still "ready"
    p.refresh_from_db()
    src = scene_source(scene_inputs(files_at(p), "sh010"))
    Render.objects.create(project=p, shot="sh010", quality="final", source="old", first=1, last=10, outputs={"mp4": "m0", "poster": "p0"})
    r = next(x for x in c.get("/api/projects/poc/board/").json()["shots"] if x["slug"] == "sh010")
    assert r["status"] == "ready" and r["render"]["stale"] and r["render"]["poster"] == "p0"
    # a preview of the current version: rendered, and preferred over the stale final
    Render.objects.create(project=p, shot="sh010", quality="preview", source=src, first=1, last=10, outputs={"mp4": "m1", "poster": "p1"})
    r = next(x for x in c.get("/api/projects/poc/board/").json()["shots"] if x["slug"] == "sh010")
    assert r["status"] == "rendered" and not r["render"]["stale"] and r["render"]["quality"] == "preview"
    # a change waiting for approval wins
    cs = Changeset.objects.create(project=p, target="scenes/sh010", summary="lip sync")
    ChangesetItem.objects.create(changeset=cs, path="scenes/sh010/sh010.blend", old_hash="a", new_hash="b")
    b = c.get("/api/projects/poc/board/").json()
    r = next(x for x in b["shots"] if x["slug"] == "sh010")
    assert r["status"] == "needs_review" and r["pending"] == 1 and b["counts"]["needs_review"] == 1
    # the motion check of its characters, from when its Scene sheet was made
    assert r["motion_issues"] is None
    from production.models import DerivedFile
    job = Job.objects.create(project=p, type="derive.scene", target="scenes/sh010", status="done",
                             result={"motion_issues": {"CHAR • Viktor": 2, "CHAR • Mira": 1}})
    DerivedFile.objects.update_or_create(project=p, source_hash=src, kind="sheet", defaults={"blob": "s", "job": job})
    b = c.get("/api/projects/poc/board/").json()
    assert next(x for x in b["shots"] if x["slug"] == "sh010")["motion_issues"] == 3 and b["counts"]["motion_issues"] == 3
    assert next(x for x in b["shots"] if x["slug"] == "sh010")["motion_kinds"] is None      # a sheet from before the kinds
    # by kind, from sheets made since the workers report them
    job.result = dict(job.result, motion_kinds={"foot_slap": 2, "mouth_shut_loud": 1})
    job.save(update_fields=["result"])
    b = c.get("/api/projects/poc/board/").json()
    assert next(x for x in b["shots"] if x["slug"] == "sh010")["motion_kinds"] == {"foot_slap": 2, "mouth_shut_loud": 1}
    assert b["counts"]["motion_kinds"] == {"foot_slap": 2, "mouth_shut_loud": 1}


def test_board_without_a_script(setup):
    c, _, _ = setup
    b = c.get("/api/projects/poc/board/").json()
    assert b == {"script_imported": False, "scenes": [], "shots": [], "counts": {"no_file": 0, "needs_review": 0, "ready": 0, "rendered": 0}}
