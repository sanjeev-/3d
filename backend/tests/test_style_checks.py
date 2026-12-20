"""Golden-image style checks, part 1: approved reference stills per view, and comparisons against them (no renders)."""
import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile

from dolly_core import png
from projects.revisions import commit, files_at

from .test_production import setup, store  # noqa: F401  (fixtures)


def still(coat=(0.18, 0.2, 0.32)):
    img = np.ones((90, 120, 3)) * 0.98
    img[30:80, 40:80] = coat
    return png.write(img)


def upload(data, name="ref.png"):
    return SimpleUploadedFile(name, data, content_type="image/png")


def test_references_and_comparisons(setup, store):
    c, p, _ = setup
    url = "/api/projects/poc/references/"
    assert c.post(url, {"target": "nowhere/x", "view": "front", "file": upload(still())}).status_code == 400
    assert c.post(url, {"target": "characters/viktor", "view": "Front Left!", "file": upload(still())}).status_code == 400
    assert c.post(url, {"target": "characters/viktor", "view": "front", "file": upload(b"not a png")}).status_code == 400
    r = c.post(url, {"target": "characters/viktor", "view": "three_quarter", "file": upload(still()), "notes": "approved look"})
    assert r.status_code == 201, r.json()
    ref = r.json()
    assert (ref["width"], ref["height"]) == (120, 90) and ref["approved_by"] == "w" and ref["latest"] is None
    assert c.get(f"/api/projects/poc/blob/{ref['blob']}/").status_code == 302                  # served to the page
    # compare: the same still scores 0; a recoloured coat scores higher, with a heat map
    same = c.post(f"{url}{ref['id']}/compare/", {"file": upload(still(), "new.png")}).json()
    assert same["metrics"]["score"] == 0 and same["metrics"]["changed"] == 0
    red = c.post(f"{url}{ref['id']}/compare/", {"file": upload(still((0.5, 0.1, 0.1)), "new.png"), "source_hash": "abc"}).json()
    assert red["metrics"]["score"] > 0.1 and red["source_hash"] == "abc"
    assert png.read(store.get_bytes(red["heat_map"])).shape == (90, 120, 3)
    assert c.get(f"/api/projects/poc/blob/{red['heat_map']}/").status_code == 302
    hist = c.get(f"{url}{ref['id']}/compare/").json()
    assert [h["id"] for h in hist] == [red["id"], same["id"]]
    # a still already in the project can be compared by its hash; anything else is refused
    h = store.put_bytes(still((0.18, 0.2, 0.4)))
    assert c.post(f"{url}{ref['id']}/compare/", {"blob": h}, format="json").status_code == 400          # not a project file
    p.refresh_from_db()
    commit(p, dict(files_at(p), **{"characters/viktor/refs/turn.png": h}), "ref", "t", expected_parent=p.head_revision, store=store)
    assert c.post(f"{url}{ref['id']}/compare/", {"blob": h}, format="json").status_code == 201
    # approving a new reference for the view retires the old one; both stay in the history
    new = c.post(url, {"target": "characters/viktor", "view": "three_quarter", "file": upload(still((0.2, 0.2, 0.3)))}).json()
    active = c.get(f"{url}?target=characters/viktor").json()
    assert [x["id"] for x in active] == [new["id"]] and active[0]["comparisons"] == 0
    everything = c.get(f"{url}?target=characters/viktor&all=1").json()
    assert {x["id"] for x in everything} == {ref["id"], new["id"]}
    assert next(x for x in everything if x["id"] == ref["id"])["latest"]["metrics"]["score"] > 0
    assert c.delete(f"{url}{new['id']}/").json()["retired_at"]
    assert c.get(f"{url}?target=characters/viktor").json() == []
