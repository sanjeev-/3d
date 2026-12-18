import shutil
from pathlib import Path

import boto3
import pytest
from django.contrib.auth import get_user_model
from moto import mock_aws
from rest_framework.test import APIClient

from accounts.models import Membership, Org
from dolly_core.screenplay import rtf
from dolly_core.screenplay.model import script_documents
from dolly_core.storage import Store
from projects.models import Project
from projects.revisions import commit

REPO = Path(__file__).resolve().parents[2]
SCRIV = REPO / "projects/poc_mystery_remake/script/POC_Mystery_Reshoot.scriv"
pytestmark = pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")


@pytest.fixture
def store(monkeypatch):
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="dolly-test-bucket")
        st = Store(s3, "dolly-test-bucket", "t/")
        monkeypatch.setattr("screenplay.views.store_from_env", lambda: st)
        yield st


@pytest.fixture
def client_and_project(db, store):
    org = Org.objects.create(slug="studio", name="Studio")
    p = Project.objects.create(slug="poc", org=org, title="POC")
    files, _ = store.upload_tree(SCRIV)
    commit(p, {f"screenplay/source/POC_Mystery_Reshoot.scriv/{k}": v for k, v in files.items()}, "import", "t", None,
           store=store)
    u = get_user_model().objects.create_user("w", password="pw-123456!")
    Membership.objects.create(user=u, org=org, role="owner")
    c = APIClient()
    c.force_authenticate(u)
    return c, p


def folder_upload(c, slug, folder: Path):
    files, paths = [], []
    for f in sorted(folder.rglob("*")):
        if f.is_file():
            paths.append(f"{folder.name}/{f.relative_to(folder).as_posix()}")
            files.append(open(f, "rb"))
    try:
        return c.post(f"/api/projects/{slug}/screenplay/import/", {"files": files, "paths": paths}, format="multipart")
    finally:
        [f.close() for f in files]


def test_import_from_project_files(client_and_project):
    c, p = client_and_project
    assert c.get("/api/projects/poc/screenplay/").status_code == 204
    r = c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json")
    assert r.status_code == 201, r.json()
    d = r.json()
    assert d["summary"]["scenes"] == 5 and d["summary"]["elements"] == 129
    assert {s["change"] for s in d["scenes"]} == {"first"}
    assert d["scenes"][0]["location"] == "PRIVATE CLUB - LOUNGE"
    assert any(ch["name"] == "VIKTOR" for ch in d["characters"])
    assert c.get("/api/projects/poc/screenplay/").json()["id"] == d["id"]
    f = c.get("/api/projects/poc/screenplay/fountain/")
    assert f.status_code == 200 and b"INT. PRIVATE CLUB - LOUNGE - NIGHT" in f.content


def test_upload_edited_scriv_makes_revision_and_diff(client_and_project, tmp_path):
    c, p = client_and_project
    first = c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json").json()
    edited = tmp_path / "POC_Mystery_Reshoot.scriv"
    shutil.copytree(SCRIV, edited)
    doc = script_documents(edited)[0]["path"]
    text = doc.read_text(encoding="latin-1")
    target = rtf.scenes(rtf.elements(text))[1]
    new = [{"type": e["type"], "text": e["text"]} for e in target["elements"]]
    new[2]["text"] = "YURIY steps out of the men’s bathroom, drying his hands."
    doc.write_text(rtf.splice_scene(text, target, new), encoding="latin-1")
    r = folder_upload(c, "poc", edited)
    assert r.status_code == 201, r.json()
    d = r.json()
    assert d["origin"] == "upload" and d["revision"] == 2
    p.refresh_from_db()
    assert p.head_revision == 2
    assert [s["change"] for s in d["scenes"]] == ["unchanged", "changed", "unchanged", "unchanged", "unchanged"]
    assert [s["id"] for s in d["scenes"]] == [s["id"] for s in first["scenes"]]       # identities kept
    changed = d["scenes"][1]
    assert [o["op"] for o in changed["diff"] if o["op"] != "equal"] == ["replace"]
    assert d["summary"]["changed"] == 1 and d["summary"]["removed"] == 0
    assert len(c.get("/api/projects/poc/screenplay/imports/").json()) == 2


def test_upload_rejects_non_scriv(client_and_project, tmp_path):
    c, _ = client_and_project
    junk = tmp_path / "notes"
    junk.mkdir()
    (junk / "a.txt").write_text("hi")
    assert folder_upload(c, "poc", junk).status_code == 400


def test_beats_default_save_and_switch(client_and_project):
    c, _ = client_and_project
    d = c.get("/api/projects/poc/beats/").json()
    assert d["framework"] == "three_act" and d["beats"][0]["name"] == "Setup"
    d["beats"][0]["notes"] = "Viktor waits"
    d["beats"][0]["scenes"] = ["abc"]
    r = c.put("/api/projects/poc/beats/", d, format="json").json()
    assert r["beats"][0]["notes"] == "Viktor waits" and r["beats"][0]["scenes"] == ["abc"]
    r = c.put("/api/projects/poc/beats/", {"framework": "save_the_cat"}, format="json").json()
    assert r["framework"] == "save_the_cat" and len(r["beats"]) == 15
    assert c.put("/api/projects/poc/beats/", {"framework": "nope"}, format="json").status_code == 400
    assert len(c.get("/api/beat-frameworks/").json()) == 3


def test_screenplay_is_org_scoped(client_and_project):
    c, _ = client_and_project
    other = Project.objects.create(slug="other", org=Org.objects.create(slug="x", name="X"), title="Other")
    assert c.get(f"/api/projects/{other.slug}/screenplay/").status_code == 404
    assert c.post(f"/api/projects/{other.slug}/screenplay/import/", {"source": "project"}, format="json").status_code == 404
    assert c.get(f"/api/projects/{other.slug}/beats/").status_code == 404
