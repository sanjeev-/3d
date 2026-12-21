"""Shot notes and approvals: open until resolved; an approval holds only while the shot file is that version."""
from production.models import Shot
from projects.revisions import commit, files_at
from screenplay.services import record_import

from .test_dialogue import script
from .test_production import setup, spawned, store  # noqa: F401  (fixtures)


def test_notes_open_resolve_reopen(setup):
    c, p, u = setup
    d = c.get("/api/projects/poc/shots/sh010/notes/").json()
    assert d == {"shot": "sh010", "has_file": True, "notes": [], "open": 0, "approval": None, "cleared": None}
    assert c.post("/api/projects/poc/shots/sh010/notes/", {"text": "  "}, format="json").status_code == 400
    c.post("/api/projects/poc/shots/sh010/notes/", {"text": "Eyeline is off at the cut"}, format="json")
    d = c.post("/api/projects/poc/shots/sh010/notes/", {"text": "Hold two more frames"}, format="json").json()
    assert d["open"] == 2 and [n["text"] for n in d["notes"]] == ["Eyeline is off at the cut", "Hold two more frames"]
    assert d["notes"][0]["author"] == "w" and not d["notes"][0]["resolved"]
    first = d["notes"][0]["id"]
    d = c.post(f"/api/projects/poc/shots/sh010/notes/{first}/resolve/", {}, format="json").json()
    assert d["open"] == 1 and d["notes"][-1]["id"] == first and d["notes"][-1]["resolved_by"] == "w"   # resolved sink
    d = c.post(f"/api/projects/poc/shots/sh010/notes/{first}/resolve/", {"resolved": False}, format="json").json()
    assert d["open"] == 2 and d["notes"][0]["id"] == first
    assert c.post("/api/projects/poc/shots/sh020/notes/999/resolve/", {}, format="json").status_code == 404


def test_approval_records_the_version_and_clears_when_the_file_changes(setup, store):
    c, p, u = setup
    assert c.post("/api/projects/poc/shots/sh999/approve/").status_code == 400          # no file
    d = c.post("/api/projects/poc/shots/sh010/approve/").json()
    p.refresh_from_db()
    v1 = files_at(p)["scenes/sh010/sh010.blend"]
    assert d["approval"]["by"] == "w" and d["approval"]["blend_hash"] == v1 and d["approval"]["current"]
    assert d["approval"]["revision"] == p.head_revision
    c.post("/api/projects/poc/shots/sh010/approve/")                                    # approving again is the same approval
    from production.models import ShotApproval
    assert ShotApproval.objects.count() == 1
    files = dict(files_at(p), **{"scenes/sh010/sh010.blend": store.put_bytes(b"scene v2")})
    commit(p, files, "the shot changed", "t", p.head_revision, store=store)
    d = c.get("/api/projects/poc/shots/sh010/notes/").json()
    assert d["approval"] is None and d["cleared"]["blend_hash"] == v1 and not d["cleared"]["current"]
    d = c.post("/api/projects/poc/shots/sh010/approve/").json()
    assert d["approval"]["current"] and ShotApproval.objects.count() == 2 and d["cleared"] is None
    d = c.delete("/api/projects/poc/shots/sh010/approve/").json()
    assert d["approval"] is None and d["cleared"] is None


def test_the_board_counts_open_notes_and_approvals(setup):
    c, p, u = setup
    imp = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = imp.scenes.order_by("order").first()
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=0, slug="sh010", start=0, end=6, text_hash="x")
    Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=1, slug="sc01_sh020", start=7, end=10, text_hash="y")
    c.post("/api/projects/poc/shots/sh010/notes/", {"text": "Eyeline"}, format="json")
    c.post("/api/projects/poc/shots/sc01_sh020/notes/", {"text": "Needs a file"}, format="json")
    c.post("/api/projects/poc/shots/sh010/approve/")
    b = c.get("/api/projects/poc/board/").json()
    rows = {r["slug"]: r for r in b["shots"]}
    assert rows["sh010"]["notes_open"] == 1 and rows["sh010"]["signed_off"]["by"] == "w"
    assert rows["sc01_sh020"]["notes_open"] == 1 and rows["sc01_sh020"]["signed_off"] is None
    assert b["counts"]["notes_open"] == 2 and b["counts"]["signed_off"] == 1


def test_notes_and_approvals_are_in_what_changed(setup):
    c, p, u = setup
    c.post("/api/projects/poc/shots/sh010/notes/", {"text": "Eyeline"}, format="json")
    c.post("/api/projects/poc/shots/sh010/approve/")
    got = c.get("/api/projects/poc/activity/?hours=24").json()["approvals"]
    kinds = {a["kind"]: a for a in got}
    assert kinds["shot"]["target"] == "scenes/sh010" and kinds["shot"]["state"] == "approved" and kinds["shot"]["by"] == "w"
    assert kinds["note"]["what"] == "Note on sh010: Eyeline" and kinds["note"]["state"] == "open"
