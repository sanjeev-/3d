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


def test_decide_from_the_list(setup, store, monkeypatch):
    """A proposed start frame and a scene's proposed shots are approved right from Waiting for you, through the same
    endpoints as the Performance panel and the shot editor, and refused when the proposal changed since."""
    c, p, u = setup
    monkeypatch.setattr("production.waiting.store_from_env", lambda: store)
    monkeypatch.setattr("production.performance.store_from_env", lambda: store)
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sc01_sh010", start=0, end=6, text_hash="x")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")
    late = dict(take([(0.5, 1.5)], start_frame=1049, applied=[{"job": "job-x", "start_frame": 1049}]), files={})
    files = dict(files_at(p), **{"scenes/sh010/performance.json": store.put_bytes(json.dumps({"items": [late]}).encode())})
    commit(p, files, "takes", "t", p.head_revision, store=store)
    p.refresh_from_db()
    DerivedFile.objects.create(project=p, source_hash=scene_source(scene_inputs(files_at(p), "sh010")), kind="sheet",
                               blob=store.put_bytes(json.dumps(dict(SHEET, characters=[], libraries=[])).encode()))
    rows = {r["kind"]: r for r in c.get("/api/projects/poc/waiting/").json()["rows"]}
    dl, sh = rows["dialogue"]["approve"], rows["shots"]["approve"]
    assert dl == {"path": "/projects/poc/shots/sh010/performance/a1/start/", "method": "POST", "json": {"start_frame": 1031},
                  "label": "Start at frame 1031", "writes": dl["writes"]}
    assert dl["writes"].startswith("Writes start frame 1031 (was 1049) to take.wav in sh010's performance") and "lip sync stays" in dl["writes"]
    assert sh["method"] == "PUT" and sh["path"] == f"/projects/poc/script-scenes/{sc1.dolly_id}/shots/"
    assert "sc01_sh010, sc01_sh020" in sh["writes"] and "No file is created" in sh["writes"]
    # a stale start frame is refused; the one shown is written
    assert c.post("/api" + dl["path"], {"start_frame": 1030}, format="json").status_code == 409
    r = c.post("/api" + dl["path"], dl["json"], format="json")
    assert r.status_code == 200 and "apply it again" in r.json()["note"]
    p.refresh_from_db()
    assert json.loads(store.get_bytes(files_at(p)["scenes/sh010/performance.json"]))["items"][0]["start_frame"] == 1031
    # the shot list changed since it was shown (a shot renamed): refused, nothing approved
    Shot.objects.filter(slug="sc01_sh020").update(title="Viktor at the bar")
    r = c.put("/api" + sh["path"], sh["json"], format="json")
    assert r.status_code == 409 and "changed since you looked" in r.json()["detail"]
    assert set(Shot.objects.values_list("status", flat=True)) == {"proposed"}
    assert c.put("/api" + sh["path"], {"as_proposed": sh["json"]["as_proposed"]}, format="json").status_code == 400   # approve only
    # shown again, approved as it stands: every shot approved, untouched otherwise
    rows = {r["kind"]: r for r in c.get("/api/projects/poc/waiting/").json()["rows"]}
    sh = rows["shots"]["approve"]
    r = c.put("/api" + sh["path"], sh["json"], format="json")
    assert r.status_code == 200 and [x["status"] for x in r.json()["shots"]] == ["approved", "approved"]
    assert [x["title"] for x in r.json()["shots"]][1] == "Viktor at the bar"
    rows = {r["kind"] for r in c.get("/api/projects/poc/waiting/").json()["rows"]}
    assert "dialogue" not in rows and "shots" not in rows
    assert c.put("/api" + sh["path"], {"approve": True, "as_proposed": r.json()["version"]}, format="json").status_code == 400  # nothing left


def test_approve_what_the_script_needs_from_the_list(setup, store, monkeypatch):
    """Each character or set the script needs carries the Characters or Sets page's Approve (spec only), saying what
    it writes; approved, it leaves the list. A name that's gone from the script is refused."""
    c, p, u = setup
    monkeypatch.setattr("production.waiting.store_from_env", lambda: store)
    record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    row = next(r for r in c.get("/api/projects/poc/waiting/").json()["rows"] if r["kind"] == "script" and r["target"] == "characters")
    mira = next(x for x in row["proposals"] if x["name"] == "Mira")
    assert [x["name"] for x in row["proposals"]] == row["names"] and mira["scenes"] == [1]
    a = mira["approve"]
    assert a["path"] == f"/projects/poc/characters/proposals/{mira['key']}/approve/" and a["method"] == "POST" and a["label"] == "Approve Mira"
    assert a["writes"] == "Writes characters/mira/character.json: the character's name and the script's own words (scene 1). No .blend is made."
    r = c.post("/api" + a["path"], a["json"], format="json")
    assert r.status_code == 201 and r.json()["slug"] == "mira"
    p.refresh_from_db()
    assert "characters/mira/character.json" in files_at(p) and not any(k.startswith("characters/mira/") and k.endswith(".blend") for k in files_at(p))
    rows = [r for r in c.get("/api/projects/poc/waiting/").json()["rows"] if r["kind"] == "script" and r["target"] == "characters"]
    assert all("Mira" not in r["names"] for r in rows)
    assert c.post("/api" + a["path"], a["json"], format="json").status_code == 404           # already exists: refused


def test_a_shot_list_approval_records_who_and_when(setup, store, monkeypatch):
    """VISION.md: approvals that record who approved. The shot editor's Approve and Approve from the list record the
    approver on each shot they approve; What changed lists each as one decision."""
    c, p, u = setup
    monkeypatch.setattr("production.waiting.store_from_env", lambda: store)
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1, sc2 = imp.scenes.order_by("order")
    url = f"/api/projects/poc/script-scenes/{sc1.dolly_id}/shots/"
    shots = [{"start": 0, "end": 6, "title": "Wide"}, {"start": 7, "end": 10, "title": "Close on Viktor"}]
    d = c.put(url, {"shots": shots}, format="json").json()                    # saved, not approved
    assert [(x["status"], x["approved_by"], x["approved_at"]) for x in d["shots"]] == [("proposed", None, None)] * 2
    d = c.put(url, {"shots": shots, "approve": True}, format="json").json()   # the shot editor's Approve
    assert {x["approved_by"] for x in d["shots"]} == {"w"} and len({x["approved_at"] for x in d["shots"]}) == 1
    Shot.objects.create(project=p, scene_id=sc2.dolly_id, order=0, slug="sc02_sh010", start=0, end=4, text_hash="x")
    row = next(r for r in c.get("/api/projects/poc/waiting/").json()["rows"] if r["kind"] == "shots")
    c.put("/api" + row["approve"]["path"], row["approve"]["json"], format="json")      # from the list
    sh = Shot.objects.get(slug="sc02_sh010")
    assert sh.approved_by == u and sh.approved_at is not None
    decisions = [a for a in c.get("/api/projects/poc/activity/").json()["approvals"] if a["kind"] == "shot_list"]
    assert sorted(a["what"] for a in decisions) == ["Approved the shot list of scene 1: sc01_sh010, sc01_sh020",
                                                    "Approved the shot list of scene 2: sc02_sh010"]
    assert {a["by"] for a in decisions} == {"w"} and decisions[0]["target"].startswith("scenes/script/")
    d = c.put(url, {"shots": shots}, format="json").json()                    # edited again: proposed, approval cleared
    assert [(x["status"], x["approved_by"]) for x in d["shots"]] == [("proposed", None)] * 2
