import hashlib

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
