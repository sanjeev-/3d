import io
import json

from django.core.files.uploadedfile import SimpleUploadedFile

from jobs.models import Job
from projects.revisions import files_at

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_scenes import ev


def test_style_guide_rules_palette_and_what_agents_read(setup, store, spawned):
    c, p, _ = setup
    r = c.put("/api/projects/poc/style/", {"guide": "Flat cel shading, thick ink lines.",
                                          "style": {"name": "Noir cel", "palette": [{"name": "Oxblood", "hex": "#5a1a1a"}],
                                                    "rules": {"lighting": "Low-key, one practical per room."}}}, format="json")
    assert r.status_code == 200 and r.json()["style"]["palette"] == [{"name": "Oxblood", "hex": "#5A1A1A"}]
    assert c.put("/api/projects/poc/style/", {"style": {"palette": [{"name": "x", "hex": "red"}]}}, format="json").status_code == 400
    from production.services import style_guide
    p.refresh_from_db()
    g = style_guide(files_at(p), store)
    assert "Flat cel shading" in g and "Lighting: Low-key, one practical per room." in g and "Oxblood #5A1A1A" in g
    # agent jobs get it
    assert c.post("/api/projects/poc/characters/viktor/update/", {"instructions": "x"}, format="json").status_code == 201
    assert "Oxblood" in spawned[-1]["style_guide"]


def test_base_model_create_from_base_and_rebase(setup, store, spawned, django_capture_on_commit_callbacks):
    c, p, _ = setup
    up = SimpleUploadedFile("base_adult.blend", b"BLENDER base v1")
    r = c.post("/api/projects/poc/style/base/", {"type": "adult", "file": up})
    assert r.status_code == 201 and [b["type"] for b in r.json()["base_models"]] == ["adult"]
    assert spawned[-1]["fn"] == "derive_preview" and spawned[-1]["target"] == "style/base/adult.blend"
    # Mira: in the script, no character yet -> create from base
    r = c.post("/api/projects/poc/characters/mira/from-base/", {"base": "adult", "name": "Mira"}, format="json")
    assert r.status_code == 201, r.json()
    call = spawned[-1]
    assert call["fn"] == "character_from_base" and call["target"] == "characters/mira/mira.blend" and call["name"] == "Mira"
    from jobs.services import apply_event
    job = Job.objects.get(pk=r.json()["id"])
    made = store.put_bytes(b"BLENDER mira from base")
    with django_capture_on_commit_callbacks(execute=True):
        apply_event(ev(job, 1, "done", path="characters/mira/mira.blend", new=made, base="style/base/adult.blend",
                       base_hash=call["inputs"]["style/base/adult.blend"], kept_actions=""))
    assert spawned[-1]["fn"] == "derive_preview" and spawned[-1]["target"] == "characters/mira/mira.blend"
    p.refresh_from_db()
    f = files_at(p)
    assert f["characters/mira/mira.blend"] == made
    spec = json.loads(store.get_bytes(f["characters/mira/character.json"]))
    assert spec["name"] == "Mira" and spec["base"]["hash"] == f["style/base/adult.blend"]
    assert c.post("/api/projects/poc/characters/mira/rebase/", {}, format="json").status_code == 400   # base unchanged
    # the base changes: Mira shows it, and Rebase runs an agent job you review
    c.post("/api/projects/poc/style/base/", {"type": "adult", "file": SimpleUploadedFile("b.blend", b"BLENDER base v2")})
    mira = next(e for e in c.get("/api/projects/poc/characters/").json()["items"] if e["slug"] == "mira")
    assert mira["base"]["updated"]
    r = c.post("/api/projects/poc/characters/mira/rebase/", {}, format="json")
    assert r.status_code == 201 and "Rebase this character" in spawned[-1]["instructions"]
    job = Job.objects.get(pk=r.json()["id"])
    p.refresh_from_db()
    new = store.put_bytes(b"mira rebased")
    from jobs.services import apply_event
    apply_event(ev(job, 1, "proposal", items=[{"path": "characters/mira/mira.blend", "old": files_at(p)["characters/mira/mira.blend"],
                                               "new": new, "summary": "Rebased"}], summary="x"))
    apply_event(ev(job, 2, "done", summary="x"))
    item = job.changeset.items.get()
    assert c.post(f"/api/changeset-items/{item.id}/approve/").status_code == 200
    p.refresh_from_db()
    f = files_at(p)
    assert f["characters/mira/mira.blend"] == new
    assert json.loads(store.get_bytes(f["characters/mira/character.json"]))["base"]["hash"] == f["style/base/adult.blend"]
    mira = next(e for e in c.get("/api/projects/poc/characters/").json()["items"] if e["slug"] == "mira")
    assert not mira["base"]["updated"]


def test_refs_remove_and_clone(setup, store, spawned):
    c, p, org = setup
    r = c.post("/api/projects/poc/style/refs/", {"files": [SimpleUploadedFile("still 1.png", b"\x89PNG one")]})
    assert r.status_code == 201 and r.json()["refs"][0]["name"] == "still 1.png"
    assert c.post("/api/projects/poc/style/refs/", {"files": [SimpleUploadedFile("x.exe", b"MZ")]}).status_code == 400
    c.put("/api/projects/poc/style/", {"guide": "POC look"}, format="json")
    from projects.models import Project
    from projects.revisions import commit
    other = Project.objects.create(slug="other", org=p.org, title="Other")
    commit(other, {"README.md": store.put_bytes(b"hi")}, "init", "t", None, store=store)
    r = c.post("/api/projects/other/style/clone/", {"from": "poc"}, format="json")
    assert r.status_code == 200 and r.json()["guide"] == "POC look"
    assert r.json()["style"]["cloned_from"]["project"] == "poc" and r.json()["refs"][0]["name"] == "still 1.png"
    r = c.post("/api/projects/poc/style/remove/", {"path": "style/refs/still 1.png"}, format="json")
    assert r.json()["refs"] == []
    assert c.get("/api/projects/other/style/").json()["refs"][0]["name"] == "still 1.png"   # a deep copy
