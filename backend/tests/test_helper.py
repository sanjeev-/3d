import hashlib
from pathlib import Path

from rest_framework.test import APIClient

from projects.revisions import files_at

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)


def token_client(c):
    t = c.post("/api/helper/pair/").json()
    tc = APIClient()
    tc.credentials(HTTP_AUTHORIZATION=f"Token {t['token']}")
    return tc, t


def test_pair_checkout_upload_and_save(setup, spawned, store):
    c, p, _ = setup
    tc, t = token_client(c)
    assert t["api"].endswith("/api/")
    assert APIClient().get("/api/projects/poc/checkout/?path=scenes/sh010/sh010.blend").status_code in (401, 403)
    assert tc.get("/api/projects/poc/checkout/?path=README.md").status_code == 400
    m = tc.get("/api/projects/poc/checkout/?path=scenes/sh010/sh010.blend").json()
    assert m["base"] == files_at(p)["scenes/sh010/sh010.blend"] and "settings/lounge/lounge.blend" in m["files"]
    assert set(m["urls"]) == set(m["files"].values())
    data = b"sh010 edited in Blender"
    h = hashlib.sha256(data).hexdigest()
    up = tc.post("/api/projects/poc/uploads/", {"sha256": h}, format="json").json()
    assert up["exists"] is False and "X-Amz-Signature" in up["url"] or "Signature" in up["url"]
    store.put_bytes(data)                                       # as the helper's PUT would
    r = tc.post("/api/projects/poc/save/", {"path": "scenes/sh010/sh010.blend", "sha256": h, "base": m["base"]}, format="json")
    assert r.status_code == 200, r.json()
    p.refresh_from_db()
    assert files_at(p)["scenes/sh010/sh010.blend"] == h and spawned[-1]["fn"] == "derive_scene"
    # saving again from the old base is a conflict, and nothing changes
    other = store.put_bytes(b"another edit")
    r = tc.post("/api/projects/poc/save/", {"path": "scenes/sh010/sh010.blend", "sha256": other, "base": m["base"]}, format="json")
    assert r.status_code == 409 and r.json()["current"] == h
    p.refresh_from_db()
    assert files_at(p)["scenes/sh010/sh010.blend"] == h


def test_save_checks_the_bytes_match_the_hash(setup, store):
    c, p, _ = setup
    tc, _ = token_client(c)
    fake = "0" * 64
    store.s3.put_object(Bucket=store.bucket, Key=store.blob_key(fake), Body=b"not what the hash says")
    base = files_at(p)["scenes/sh010/sh010.blend"]
    r = tc.post("/api/projects/poc/save/", {"path": "scenes/sh010/sh010.blend", "sha256": fake, "base": base}, format="json")
    assert r.status_code == 400 and "match" in r.json()["detail"]


PKG = "screenplay/source/POC_Mystery_Reshoot.scriv"


class TestClientAPI:
    """The helper's DollyAPI, pointed at Django's test client."""
    def __init__(self, tc):
        self.tc = tc

    def call(self, method, path, body=None):
        r = self.tc.get("/api/" + path) if method == "GET" else self.tc.post("/api/" + path, body or {}, format="json")
        return r.status_code, r.json()


def test_scrivener_round_trip(setup, spawned, store, tmp_path, monkeypatch):
    """Open the .scriv on the Mac, edit it in Scrivener, see the change, sync it back, and the script re-imports."""
    import re
    import pytest
    from dolly_core import helper
    from screenplay.services import current_import, import_from_project
    c, p, _ = setup
    if not any(k.startswith(PKG + "/") for k in files_at(p)):
        pytest.skip("needs the sample .scriv")
    import_from_project(p, store)
    tc, _ = token_client(c)
    api = TestClientAPI(tc)
    monkeypatch.setattr(helper, "WORKDIR", tmp_path / "Dolly")
    blob = lambda url: re.search(r"[0-9a-f]{64}", url).group(0)
    monkeypatch.setattr(helper, "download", lambda url, dest: (dest.parent.mkdir(parents=True, exist_ok=True),
                                                               dest.write_bytes(store.get_bytes(blob(url)))))

    class Put:                                                   # the signed S3 PUT
        def __init__(self, req, timeout=None):
            store.put_bytes(req.data.read())
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(helper.urllib.request, "urlopen", Put)

    out = helper.checkout_scriv(api, "poc", PKG)
    folder = tmp_path / "Dolly/poc" / PKG
    assert out["folder"] == str(folder) and out["downloaded"] > 5 and (folder / "Files").is_dir()
    st = helper.scriv_status(api, "poc", PKG)
    assert st["opened"] and not st["edited"] and not st["dolly_newer"]

    # edit a scene in Scrivener: rename a character in one document's RTF
    doc = next(f for f in folder.glob("Files/Data/*/content.rtf") if b"VIKTOR" in f.read_bytes().upper())
    raw = doc.read_bytes()
    word = re.search(rb"(?i)viktor", raw).group(0)
    doc.write_bytes(raw.replace(word, b"VIKTORIA", 1))
    (folder / "user.lock").write_text("open")                    # Scrivener's lock never syncs
    st = helper.scriv_status(api, "poc", PKG)
    assert st["edited"] and st["changed"] == [doc.relative_to(folder).as_posix()] and st["open_in_scrivener"]

    before = p.head_revision
    r = helper.sync_scriv(api, "poc", PKG)
    p.refresh_from_db()
    assert r["revision"] == p.head_revision == before + 1 and "import" in r
    assert store.get_bytes(files_at(p)[f"{PKG}/{doc.relative_to(folder).as_posix()}"]) == doc.read_bytes()
    assert not any(k.endswith("user.lock") for k in files_at(p))
    assert current_import(p).revision == p.head_revision
    assert not helper.scriv_status(api, "poc", PKG)["edited"]

    # Dolly changes the package (e.g. Save to Scrivener) while there are unsynced edits here: the sync is refused,
    # and updating moves the local edits aside instead of overwriting them
    files = files_at(p)
    from projects.revisions import commit
    other = next(k for k in files if k.startswith(PKG + "/") and k.endswith(".rtf") and k != f"{PKG}/{doc.relative_to(folder).as_posix()}")
    commit(p, dict(files, **{other: store.put_bytes(b"{\\rtf1 fixed in Dolly}")}), "fix", "t", p.head_revision, store=store)
    doc.write_bytes(doc.read_bytes() + b" ")
    st = helper.scriv_status(api, "poc", PKG)
    assert st["edited"] and st["dolly_newer"]
    assert helper.sync_scriv(api, "poc", PKG)["conflict"]
    out = helper.checkout_scriv(api, "poc", PKG)
    assert out["kept"] and ".mine-" in out["kept"] and Path(out["kept"]).is_dir()
    st = helper.scriv_status(api, "poc", PKG)
    assert not st["edited"] and not st["dolly_newer"]


def test_linked_script_in_writing_found_by_id_synced_in_place(setup, spawned, store, tmp_path, monkeypatch):
    """A project linked to a script in writing/: found by its Scrivener ID (rename and move keep the link), your copy
    is never replaced when you link it, edits sync from writing/ itself, and a Finder duplicate is refused."""
    import re
    import shutil
    import pytest
    from dolly_core import helper
    from screenplay.services import import_from_project
    c, p, _ = setup
    if not any(k.startswith(PKG + "/") for k in files_at(p)):
        pytest.skip("needs the sample .scriv")
    import_from_project(p, store)
    tc, _ = token_client(c)
    api = TestClientAPI(tc)
    writing = tmp_path / "writing"
    monkeypatch.setattr(helper, "WORKDIR", tmp_path / "Dolly")
    monkeypatch.setattr(helper, "WRITING", writing)

    class Put:
        def __init__(self, req, timeout=None):
            store.put_bytes(req.data.read())
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(helper.urllib.request, "urlopen", Put)
    blob = lambda url: re.search(r"[0-9a-f]{64}", url).group(0)
    monkeypatch.setattr(helper, "download", lambda url, dest: (dest.parent.mkdir(parents=True, exist_ok=True),
                                                               dest.write_bytes(store.get_bytes(blob(url)))))
    # your script in writing/old/, as Scrivener keeps it (the same files Dolly has)
    mine = writing / "old" / "POC_Mystery_Reshoot.scriv"
    for k, h in files_at(p).items():
        if k.startswith(PKG + "/"):
            f = mine / k[len(PKG) + 1:]
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(store.get_bytes(h))
    sid = helper.script_id(mine)
    assert sid and [s["id"] for s in helper.list_scripts()] == [sid]
    # link it on the settings page
    r = c.patch("/api/projects/poc/settings/", {"script": {"id": sid.lower(), "name": "POC_Mystery_Reshoot", "path": PKG}}, format="json")
    assert r.status_code == 200 and r.json()["script"] == {"id": sid, "name": "POC_Mystery_Reshoot", "path": PKG}
    assert c.patch("/api/projects/poc/settings/", {"script": {"id": "nope", "name": "x"}}, format="json").status_code == 400
    assert not helper.scriv_status(api, "poc", PKG, sid)["opened"]
    out = helper.checkout_scriv(api, "poc", PKG, sid)
    assert out["linked"] and out["folder"] == str(mine) and out["downloaded"] == 0
    assert not (tmp_path / "Dolly/poc" / PKG).exists()                       # no second copy
    st = helper.scriv_status(api, "poc", PKG, sid)
    assert st["opened"] and not st["edited"] and not st["dolly_newer"]

    # rename it and move it up a folder in Finder: still the linked script; edit it and sync from writing/
    moved = writing / "POC Mystery (draft 2).scriv"
    shutil.move(mine, moved)
    doc = next(f for f in moved.glob("Files/Data/*/content.rtf") if b"VIKTOR" in f.read_bytes().upper())
    doc.write_bytes(doc.read_bytes().replace(re.search(rb"(?i)viktor", doc.read_bytes()).group(0), b"VIKTORIA", 1))
    st = helper.scriv_status(api, "poc", PKG, sid)
    assert st["edited"] and st["name"] == "POC Mystery (draft 2)" and st["folder"] == str(moved)
    before = p.head_revision
    r = helper.sync_scriv(api, "poc", PKG, script=sid)
    p.refresh_from_db()
    assert r["revision"] == p.head_revision == before + 1
    assert store.get_bytes(files_at(p)[f"{PKG}/{doc.relative_to(moved).as_posix()}"]) == doc.read_bytes()

    # Dolly changes it (e.g. Save to Scrivener) while you have edits: yours are set aside outside writing/
    from projects.revisions import commit
    files = files_at(p)
    other = next(k for k in files if k.startswith(PKG + "/") and k.endswith(".rtf") and k != f"{PKG}/{doc.relative_to(moved).as_posix()}")
    commit(p, dict(files, **{other: store.put_bytes(b"{\\rtf1 fixed in Dolly}")}), "fix", "t", p.head_revision, store=store)
    doc.write_bytes(doc.read_bytes() + b" ")
    assert helper.sync_scriv(api, "poc", PKG, script=sid)["conflict"]
    out = helper.checkout_scriv(api, "poc", PKG, sid)
    assert out["kept"] and str(tmp_path / "Dolly/poc/set-aside") in out["kept"]
    assert [s["folder"] for s in helper.list_scripts()] == ["POC Mystery (draft 2).scriv"]
    assert (moved / other[len(PKG) + 1:]).read_bytes() == b"{\\rtf1 fixed in Dolly}"

    # a Finder duplicate has the same ID: Dolly won't guess which one you're writing in
    shutil.copytree(moved, writing / "POC Mystery (draft 2) copy.scriv")
    with pytest.raises(RuntimeError, match="Two copies"):
        helper.scriv_status(api, "poc", PKG, sid)
    # unlinking
    assert c.patch("/api/projects/poc/settings/", {"script": None}, format="json").json()["script"] is None
