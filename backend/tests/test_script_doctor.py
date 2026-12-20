import hashlib
import shutil

import pytest

from dolly_core.screenplay import rtf
from projects.revisions import files_at
from screenplay.models import ScriptFix

from .test_production import SCRIV, setup, spawned, store  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")


@pytest.fixture
def imported(setup):
    c, p, _ = setup
    assert c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json").status_code == 201
    return c, p


def issues(c):
    return c.get("/api/projects/poc/screenplay/check/").json()["issues"]


def test_doctor_reports_formatting_and_gaps_only(imported):
    c, p = imported
    got = issues(c)
    kinds = {i["kind"] for i in got}
    assert kinds <= {"element_type", "cue_spelling", "heading", "missing_character", "missing_set"}
    polaroid = next(i for i in got if i["before"] and i["before"]["text"] == "INSERT - POLAROID")
    assert polaroid["fix"] == {"type": "shot", "text": "INSERT - POLAROID"}            # type only, words untouched
    victor = next(i for i in got if i["kind"] == "cue_spelling")
    assert victor["fix"]["text"] == "MEDIUM - ON VIKTOR"
    assert any(i["kind"] == "missing_set" and "BATHROOM HALLWAY" in i["message"] for i in got)
    # nothing ever touches dialogue or action words
    for i in got:
        if i["fix"]:
            assert i["before"]["type"] not in ("dialogue", "parenthetical")


def test_save_to_scrivener_changes_only_the_fixed_paragraphs(imported, store, tmp_path):
    c, p = imported
    local = tmp_path / "POC_Mystery_Reshoot.scriv"
    shutil.copytree(SCRIV, local, ignore=shutil.ignore_patterns("user.lock"))
    assert c.put("/api/projects/poc/screenplay/scrivener-path/", {"path": str(tmp_path / "nope.scriv")}, format="json").status_code == 400
    assert c.put("/api/projects/poc/screenplay/scrivener-path/", {"path": str(local)}, format="json").status_code == 200
    got = issues(c)
    pick = [next(i for i in got if i["before"] and i["before"]["text"] == "INSERT - POLAROID"),
            next(i for i in got if i["kind"] == "cue_spelling")]
    for i in pick:
        d = c.post("/api/projects/poc/screenplay/fixes/", {"issue_id": i["id"]}, format="json").json()
    assert len(d["approved"]) == 2 and not any(a["stale"] for a in d["approved"])
    doc = ScriptFix.objects.first().source["doc"]
    before_local = (local / "Files/Data" / doc / "content.rtf").read_bytes()
    (local / "Files/user.lock").write_text("x")                                        # Scrivener has it open
    r = c.post("/api/projects/poc/screenplay/save-to-scrivener/")
    assert r.status_code == 409 and "open" in r.json()["detail"]
    (local / "Files/user.lock").unlink()
    r = c.post("/api/projects/poc/screenplay/save-to-scrivener/")
    assert r.status_code == 200, r.json()
    after_local = (local / "Files/Data" / doc / "content.rtf").read_bytes()
    old_els, new_els = rtf.elements(before_local.decode("latin-1")), rtf.elements(after_local.decode("latin-1"))
    changed = [(a["type"], a["text"], b["type"], b["text"]) for a, b in zip(old_els, new_els) if (a["type"], a["text"]) != (b["type"], b["text"])]
    assert len(old_els) == len(new_els) and sorted(changed) == sorted([
        ("action", "INSERT - POLAROID", "shot", "INSERT - POLAROID"), ("shot", "MEDIUM - ON VICTOR", "shot", "MEDIUM - ON VIKTOR")])
    sums = (local / "Files/Data/docs.checksum").read_text()
    assert f"{doc}/content.rtf={hashlib.sha1(after_local).hexdigest()}" in sums
    p.refresh_from_db()
    assert store.get_bytes(files_at(p)[f"screenplay/source/POC_Mystery_Reshoot.scriv/Files/Data/{doc}/content.rtf"]) == after_local
    assert ScriptFix.objects.filter(status="saved").count() == 2
    # Dolly re-imported: the fixes are gone from the list because the script now has them
    texts = [i["before"]["text"] for i in issues(c) if i["before"]]
    assert "INSERT - POLAROID" not in texts and "MEDIUM - ON VICTOR" not in texts


def test_save_refuses_when_scrivener_has_unimported_changes(imported, tmp_path):
    c, p = imported
    local = tmp_path / "POC_Mystery_Reshoot.scriv"
    shutil.copytree(SCRIV, local, ignore=shutil.ignore_patterns("user.lock"))
    c.put("/api/projects/poc/screenplay/scrivener-path/", {"path": str(local)}, format="json")
    i = next(i for i in issues(c) if i["kind"] == "cue_spelling")
    c.post("/api/projects/poc/screenplay/fixes/", {"issue_id": i["id"]}, format="json")
    doc = ScriptFix.objects.first().source["doc"]
    f = local / "Files/Data" / doc / "content.rtf"
    f.write_bytes(f.read_bytes().replace(b"He waits.", b"He waits, longer."))           # you kept writing in Scrivener
    edited = f.read_bytes()
    r = c.post("/api/projects/poc/screenplay/save-to-scrivener/")
    assert r.status_code == 409 and "Import it first" in r.json()["detail"]
    assert f.read_bytes() == edited and ScriptFix.objects.get().status == "approved"   # nothing written
    # undoing an approval
    assert c.delete(f"/api/projects/poc/screenplay/fixes/{i['id']}/").json()["approved"] == []


def test_approve_all_like_this_and_undo(imported):
    c, p = imported
    got = issues(c)
    camera = [i for i in got if i.get("group") == "element_type:action>shot"]
    assert len(camera) >= 3                                          # INSERT - POLAROID, BACK TO SCENE, ...
    spelled = [i for i in got if i["kind"] == "cue_spelling"]
    assert spelled and all(i["group"].endswith("VICTOR>VIKTOR") for i in spelled if "VICTOR" in i["before"]["text"].upper())
    assert all("group" not in i for i in got if not i["fix"])         # only fixes group
    # approve one by hand first: the group approves the rest
    c.post("/api/projects/poc/screenplay/fixes/", {"issue_id": camera[0]["id"]}, format="json")
    r = c.post("/api/projects/poc/screenplay/fixes/group/", {"group": "element_type:action>shot"}, format="json").json()
    assert r["approved"] == len(camera) - 1 and r["batch"]
    states = {i["id"]: i["state"] for i in r["issues"]}
    assert all(states[i["id"]] == "approved" for i in camera)
    assert all(states[i["id"]] == "open" for i in got if i["fix"] and i.get("group") != "element_type:action>shot")   # nothing else
    assert ScriptFix.objects.filter(batch=r["batch"]).count() == len(camera) - 1
    assert c.post("/api/projects/poc/screenplay/fixes/group/", {"group": "element_type:action>shot"}, format="json").status_code == 400
    # undo the batch: the hand-approved one stays
    u = c.delete(f"/api/projects/poc/screenplay/fixes/batch/{r['batch']}/").json()
    assert u["undone"] == len(camera) - 1
    states = {i["id"]: i["state"] for i in u["issues"]}
    assert states[camera[0]["id"]] == "approved" and all(states[i["id"]] == "open" for i in camera[1:])
