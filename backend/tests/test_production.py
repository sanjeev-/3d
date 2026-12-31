import json
import time
from pathlib import Path

import boto3
import pytest
from django.contrib.auth import get_user_model
from moto import mock_aws
from rest_framework.test import APIClient

from accounts.models import Membership, Org
from changes.models import ChangesetItem
from dolly_core.storage import Store
from jobs.models import Job
from jobs.services import apply_event
from production.models import DerivedFile
from production.services import match_characters, match_settings
from projects.models import Project
from projects.revisions import commit, files_at

REPO = Path(__file__).resolve().parents[2]
SCRIV = REPO / "projects/poc_mystery_remake/script/POC_Mystery_Reshoot.scriv"


@pytest.fixture
def store(monkeypatch):
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="dolly-test-bucket")
        st = Store(s3, "dolly-test-bucket", "t/")
        for mod in ("production.views", "production.builders", "production.shots", "production.style", "production.performance", "production.helper", "production.review", "production.latest", "production.dialogue", "production.board", "production.activity", "screenplay.views", "changes.views"):
            monkeypatch.setattr(f"{mod}.store_from_env", lambda: st)
        yield st


@pytest.fixture
def spawned(monkeypatch):
    calls = []
    def fake(app, fn, **kw):
        calls.append({"app": app, "fn": fn, **kw}); return "fc-" + kw["job_id"]
    monkeypatch.setattr("jobs.services.modal_spawn", fake)
    return calls


@pytest.fixture
def setup(db, store):
    org = Org.objects.create(slug="studio", name="Studio")
    p = Project.objects.create(slug="poc", org=org, title="POC")
    files = {
        "characters/viktor/viktor.blend": store.put_bytes(b"viktor v1"),
        "characters/viktor/support/tex.png": store.put_bytes(b"png"),
        "characters/_library/shared.blend": store.put_bytes(b"shared chars"),
        "settings/lounge/lounge.blend": store.put_bytes(b"lounge v1"),
        "settings/_library/assets/glass.blend": store.put_bytes(b"glass"),
        "scenes/sh010/sh010.blend": store.put_bytes(b"scene"),
    }
    if SCRIV.exists():
        up, _ = store.upload_tree(SCRIV)
        files.update({f"screenplay/source/POC_Mystery_Reshoot.scriv/{k}": v for k, v in up.items()})
    commit(p, files, "import", "t", None, store=store)
    u = get_user_model().objects.create_user("w", password="pw-123456!")
    Membership.objects.create(user=u, org=org, role="owner")
    c = APIClient(); c.force_authenticate(u)
    return c, p, u


def ev(job, seq, kind, **data):
    return {"job_id": job.id, "seq": seq, "type": kind, "ts": time.time(), "data": data}


def test_matching_rules():
    chars = [{"slug": "viktor", "name": "Viktor", "aliases": []}, {"slug": "mira", "name": "Mira", "aliases": ["YOUNG MIRA"]}]
    m = match_characters(chars, [{"name": "VIKTOR", "scenes": [0, 4]}, {"name": "YOUNG MIRA", "scenes": [2]},
                                 {"name": "FEMALE FIGURE", "scenes": [0]}])
    assert m["matched"]["viktor"]["scenes"] == [0, 4] and m["matched"]["mira"]["cues"] == ["YOUNG MIRA"]
    assert [x["name"] for x in m["missing"]] == ["FEMALE FIGURE"]
    sets = [{"slug": "lounge", "name": "Lounge", "aliases": []}]
    s = match_settings(sets, [{"name": "PRIVATE CLUB - LOUNGE", "scenes": [0]}, {"name": "PRIVATE CLUB - BATHROOM HALLWAY", "scenes": [1]}])
    assert "lounge" in s["matched"] and [x["name"] for x in s["missing"]] == ["PRIVATE CLUB - BATHROOM HALLWAY"]


@pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")
def test_characters_view_cross_checks_script(setup):
    c, p, _ = setup
    c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json")
    d = c.get("/api/projects/poc/characters/").json()
    assert [i["slug"] for i in d["items"]] == ["viktor"]               # _library is not a character
    assert d["items"][0]["in_script"]["cues"] and d["items"][0]["blend"] == "characters/viktor/viktor.blend"
    missing = {m["name"] for m in d["script"]["missing"]}
    assert missing == {"MIRA", "FEMALE FIGURE"}                        # cues with no character yet
    s = c.get("/api/projects/poc/sets/").json()
    assert [i["slug"] for i in s["items"]] == ["lounge"] and s["items"][0]["in_script"]["locations"] == ["PRIVATE CLUB - LOUNGE"]


def test_add_character_and_edit_spec_make_revisions(setup, store):
    c, p, _ = setup
    r = c.post("/api/projects/poc/characters/", {"name": "MIRA"}, format="json")
    assert r.status_code == 201 and r.json()["slug"] == "mira"
    p.refresh_from_db()
    assert p.head_revision == 2 and "characters/mira/character.json" in files_at(p)
    assert c.post("/api/projects/poc/characters/", {"name": "Mira"}, format="json").status_code == 400
    spec = {"name": "Viktor", "aliases": ["VIKTOR (V.O.)", ""], "hair": "salt and pepper", "bogus": "dropped"}
    r = c.put("/api/projects/poc/characters/viktor/spec/", {"spec": spec}, format="json").json()
    assert r["revision"] == 3 and "bogus" not in r["spec"] and r["spec"]["aliases"] == ["VIKTOR (V.O.)"]
    item = next(i for i in c.get("/api/projects/poc/characters/").json()["items"] if i["slug"] == "viktor")
    assert item["spec"]["hair"] == "salt and pepper"


def test_update_job_gets_its_inputs(setup, spawned):
    c, p, _ = setup
    assert c.post("/api/projects/poc/characters/viktor/update/", {"instructions": ""}, format="json").status_code == 400
    r = c.post("/api/projects/poc/characters/viktor/update/", {"instructions": "Auburn brows."}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "agent_job" and call["kind"] == "character" and call["target"] == "characters/viktor/viktor.blend"
    assert set(call["inputs"]) == {"characters/viktor/viktor.blend", "characters/viktor/support/tex.png",
                                   "characters/_library/shared.blend", "settings/_library/assets/glass.blend"}
    assert call["instructions"] == "Auburn brows." and call["provider"] == {"kind": "claude_code"}
    assert Job.objects.get(pk=r.json()["id"]).params["base_revision"] == 1
    assert c.post("/api/projects/poc/characters/nobody/update/", {"instructions": "x"}, format="json").status_code == 400
    r = c.post("/api/projects/poc/characters/viktor/update/", {"instructions": "x", "provider": {"kind": "codex", "model": "gpt-6.3-astra"}},
               format="json")
    assert r.status_code == 201 and r.json()["provider"] == "codex"
    assert spawned[-1]["provider"] == {"kind": "codex", "model": "gpt-6.3-astra"}
    assert spawned[-1]["control"] == "scripts"
    r = c.post("/api/projects/poc/characters/viktor/update/", {"instructions": "x", "control": "computer_use",
               "provider": {"kind": "claude_code"}}, format="json")
    assert r.status_code == 201 and spawned[-1]["control"] == "computer_use"
    assert c.post("/api/projects/poc/characters/viktor/update/", {"instructions": "x", "control": "telepathy"},
                  format="json").status_code == 400
    for bad in ({"kind": "claude"}, {"kind": "openai"}, {"kind": "gemini"}):            # no raw-API agents for Blender work
        assert c.post("/api/projects/poc/characters/viktor/update/", {"instructions": "x", "provider": bad},
                      format="json").status_code == 400


def test_proposal_review_and_approve(setup, spawned, store, django_capture_on_commit_callbacks):
    c, p, _ = setup
    job = Job.objects.get(pk=c.post("/api/projects/poc/characters/viktor/update/", {"instructions": "Auburn brows."},
                                    format="json").json()["id"])
    old = files_at(p)["characters/viktor/viktor.blend"]
    new, before, after = store.put_bytes(b"viktor v2"), store.put_bytes(b"png-before"), store.put_bytes(b"png-after")
    apply_event(ev(job, 1, "started"))
    apply_event(ev(job, 2, "proposal", summary="Brows are auburn.", items=[
        {"path": "characters/viktor/viktor.blend", "old": old, "new": new, "summary": "Brows are auburn.",
         "steps": ["set brows"], "preview_before": before, "preview_after": after}]))
    apply_event(ev(job, 3, "done", summary="Brows are auburn.", cost_usd=0.42, changed=True))
    job.refresh_from_db()
    assert job.status == "waiting_approval" and float(job.cost_usd) == 0.42
    # the proposal started before/after videos of the file at both hashes, with its libraries
    mo = next(s for s in spawned if s["fn"] == "change_motion")
    assert mo["target"] == "characters/viktor/viktor.blend" and (mo["old"], mo["new"]) == (old, new)
    assert mo["inputs"]["characters/viktor/viktor.blend"] == old
    item = c.get("/api/projects/poc/changesets/?status=open").json()[0]["items"][0]
    assert item["motion_state"] == "rendering"
    vb, va = store.put_bytes(b"mp4-before"), store.put_bytes(b"mp4-after")
    apply_event(ev(Job.objects.get(pk=mo["job_id"]), 1, "done", before=vb, after=va))
    item = c.get("/api/projects/poc/changesets/?status=open").json()[0]["items"][0]
    assert item["motion_state"] == "ready" and (item["motion_before"], item["motion_after"]) == (vb, va)
    assert c.get(f"/api/projects/poc/blob/{va}/?as=mp4").status_code == 302
    cs = c.get("/api/projects/poc/changesets/?status=open").json()
    assert len(cs) == 1 and cs[0]["items"][0]["state"] == "pending"
    chars = c.get("/api/projects/poc/characters/").json()["items"]
    assert chars[0]["pending_changes"] == 1
    # previews are served (redirect to S3) only for this project's blobs
    assert c.get(f"/api/projects/poc/blob/{after}/").status_code == 302
    assert c.get(f"/api/projects/poc/blob/{'0' * 64}/").status_code == 404
    item_id = cs[0]["items"][0]["id"]
    with django_capture_on_commit_callbacks(execute=True):
        r = c.post(f"/api/changeset-items/{item_id}/approve/").json()
    assert r["status"] == "closed" and r["items"][0]["state"] == "approved" and r["items"][0]["applied_revision"] == 2
    p.refresh_from_db()
    assert files_at(p)["characters/viktor/viktor.blend"] == new
    job.refresh_from_db()
    assert job.status == "done"
    assert spawned[-1]["fn"] == "derive_preview" and spawned[-1]["target"] == "characters/viktor/viktor.blend"  # fresh preview


def test_conflict_and_reject(setup, spawned, store):
    c, p, _ = setup
    def propose(seq_base):
        j = Job.objects.get(pk=c.post("/api/projects/poc/sets/lounge/update/", {"instructions": "Rain."},
                                      format="json").json()["id"])
        old = files_at(p)["settings/lounge/lounge.blend"]
        apply_event(ev(j, 1, "proposal", items=[{"path": "settings/lounge/lounge.blend", "old": old,
                                                  "new": store.put_bytes(f"lounge {seq_base}".encode())}]))
        apply_event(ev(j, 2, "done"))
        return ChangesetItem.objects.get(changeset__job=j)
    a, b = propose("a"), propose("b")
    assert c.post(f"/api/changeset-items/{a.id}/approve/").json()["items"][0]["state"] == "approved"
    # b was made against the old lounge: approving it now must not overwrite a
    assert c.post(f"/api/changeset-items/{b.id}/approve/").json()["items"][0]["state"] == "conflict"
    third = propose("c")
    assert c.post(f"/api/changeset-items/{third.id}/reject/").json()["items"][0]["state"] == "rejected"
    p.refresh_from_db()
    assert p.head_revision == 2


def test_preview_job_caches_derivatives(setup, spawned, store):
    c, p, _ = setup
    job = Job.objects.get(pk=c.post("/api/projects/poc/characters/viktor/preview/").json()["id"])
    call = spawned[-1]
    assert call["fn"] == "derive_preview" and call["kind"] == "character"
    src = files_at(p)["characters/viktor/viktor.blend"]
    png, info = store.put_bytes(b"\x89PNG..."), store.put_bytes(json.dumps({"materials": []}).encode())
    apply_event(ev(job, 1, "done", source=src, preview=png, inspect=info))
    assert DerivedFile.objects.filter(project=p, source_hash=src).count() == 2
    item = c.get("/api/projects/poc/characters/").json()["items"][0]
    assert item["preview"] == png and item["has_inspect"]
    assert c.get("/api/projects/poc/characters/viktor/inspect/").json() == {"materials": []}
    assert c.get(f"/api/projects/poc/blob/{png}/").status_code == 302
