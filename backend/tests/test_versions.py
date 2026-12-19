from projects.revisions import commit, files_at

from .test_production import setup, spawned, store  # noqa: F401  (fixtures)


def test_versions_list_restore_and_preview_old(setup, spawned, store):
    c, p, _ = setup
    path = "characters/viktor/viktor.blend"
    v1 = files_at(p)[path]
    for n in (2, 3):                                      # two more versions of Viktor, plus an unrelated change
        p.refresh_from_db()
        commit(p, dict(files_at(p), **{path: store.put_bytes(f"viktor v{n}".encode())}), f"Viktor v{n}", "t", p.head_revision, store=store)
        p.refresh_from_db()
        commit(p, dict(files_at(p), **{"README.md": store.put_bytes(f"readme {n}".encode())}), "readme", "t", p.head_revision, store=store)
    vs = c.get(f"/api/projects/poc/versions/?path={path}").json()["versions"]
    assert len(vs) == 3 and vs[0]["current"] and vs[-1]["hash"] == v1 and vs[0]["message"] == "Viktor v3"
    assert c.get("/api/projects/poc/versions/?path=README.md").status_code == 400
    # restore v1: a new revision; v3 is still in the history, so switching back works
    r = c.post("/api/projects/poc/versions/restore/", {"path": path, "hash": v1}, format="json")
    assert r.status_code == 200 and spawned[-1]["fn"] == "derive_preview"
    p.refresh_from_db()
    assert files_at(p)[path] == v1
    vs = c.get(f"/api/projects/poc/versions/?path={path}").json()["versions"]
    assert vs[0]["hash"] == v1 and vs[0]["current"] and vs[1]["message"] == "Viktor v3"
    assert c.post("/api/projects/poc/versions/restore/", {"path": path, "hash": "0" * 64}, format="json").status_code == 400
    # a preview of an old version renders that version's bytes
    r = c.post("/api/projects/poc/versions/preview/", {"path": path, "hash": vs[1]["hash"]}, format="json")
    assert r.status_code == 201 and spawned[-1]["inputs"][path] == vs[1]["hash"]
