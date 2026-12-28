"""What's waiting for the filmmaker across the project (production.waiting): read-only, links to where it's decided."""
import json

from changes.models import Changeset, ChangesetItem
from dolly_core.scenes import scene_inputs, scene_source
from production.models import DerivedFile, DismissedProposal, Shot, ShotNote
from projects.revisions import commit, files_at
from screenplay.services import record_import

from .test_dialogue import script
from .test_production import setup, spawned, store  # noqa: F401  (fixtures)
from .test_timing import SHEET, take


def test_nothing_waiting(setup, store, monkeypatch):
    c, p, _ = setup
    monkeypatch.setattr("production.waiting.store_from_env", lambda: store)
    d = c.get("/api/projects/poc/waiting/").json()
    assert d["total"] == 0 and d["rows"] == []


def test_everything_waiting_for_you(setup, store, monkeypatch):
    c, p, u = setup
    monkeypatch.setattr("production.waiting.store_from_env", lambda: store)
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=6, text_hash="x", status="approved")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=2, slug="sc01_sh030", start=11, end=12, text_hash="z")
    cs = Changeset.objects.create(project=p, target="characters/viktor", summary="Straighter knees")
    ChangesetItem.objects.create(changeset=cs, path="characters/viktor/viktor.blend", old_hash="a", new_hash="b", summary="Knees\nmore")
    ChangesetItem.objects.create(changeset=cs, path="characters/viktor/character.json", old_hash="a", new_hash="c")
    ChangesetItem.objects.create(changeset=cs, path="x", old_hash="a", new_hash="d", state="approved")
    ShotNote.objects.create(project=p, shot="sh010", text="Tighter on Viktor", author=u)
    ShotNote.objects.create(project=p, shot="sh010", text="Old one", author=u, resolved_by=u, resolved_at=cs.created)
    late = dict(take([(0.5, 1.5)], start_frame=1049), files={})
    files = dict(files_at(p), **{"scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": [late]}).encode())})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    p.refresh_from_db()
    DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files_at(p), "sh010")), kind="sheet",
                               blob=store.put_bytes(json.dumps(dict(SHEET, characters=[], libraries=[])).encode()))
    d = c.get("/api/projects/poc/waiting/").json()
    kinds = [r["kind"] for r in d["rows"]]
    assert kinds[:3] == ["changes", "dialogue", "shots"] and kinds[-1] == "notes"
    ch = d["rows"][0]
    assert ch["target"] == "characters/viktor" and ch["count"] == 2 and ch["text"] == "2 changes to review on characters/viktor"
    dl = d["rows"][1]
    assert dl["target"] == "scenes/sh010" and dl["what"].startswith("Start at frame 1031 instead of 1049")
    sh = d["rows"][2]
    assert sh["shots"] == ["sc01_sh020", "sc01_sh030"] and sh["text"] == "2 proposed shots to approve in scene 1"
    assert sh["target"] == f"scenes/script/{sc1.dolly_id}"
    script_rows = {r["target"]: r for r in d["rows"] if r["kind"] == "script"}
    assert "Mira" in script_rows["characters"]["names"]           # the script's Mira isn't in the project
    assert d["rows"][-1]["text"] == "1 open note on sh010" and d["rows"][-1]["what"] == "Tighter on Viktor"
    assert d["counts"]["changes"] == 2 and d["counts"]["shots"] == 2 and d["counts"]["notes"] == 1 and d["counts"]["dialogue"] == 1
    before = d["counts"]["script"]
    key = next(x for x in c.get("/api/projects/poc/characters/").json()["script"]["proposals"] if x["name"].upper() == "MIRA")["key"]
    DismissedProposal.objects.create(project=p, kind="character", key=key, name="Mira")
    assert c.get("/api/projects/poc/waiting/").json()["counts"]["script"] == before - 1   # dismissed: no longer waiting
