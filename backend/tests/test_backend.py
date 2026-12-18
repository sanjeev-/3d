import threading

import boto3
import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from moto import mock_aws
from rest_framework.test import APIClient

from accounts.models import Membership, Org
from dolly_core.storage import Store
from projects.models import Project
from projects.revisions import HeadConflict, commit, files_at


@pytest.fixture
def store():
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="dolly-test-bucket")
        yield Store(s3, "dolly-test-bucket", "t/")


@pytest.fixture
def films(db, store):
    out = {}
    for slug, org in [("film_a", "alice-studio"), ("film_b", "bob-studio")]:
        o, _ = Org.objects.get_or_create(slug=org, defaults={"name": org.replace("-", " ").title()})
        p = Project.objects.create(slug=slug, org=o, title=slug.replace("_", " ").title())
        commit(p, {"scenes/sc01/sc01.blend": store.put_bytes(f"{slug} v1".encode()),
                   "screenplay/screenplay.json": store.put_bytes(b"{}")}, "import", "test", None, store=store)
        commit(p, {"scenes/sc01/sc01.blend": store.put_bytes(f"{slug} v2".encode())}, "edit", "test", 1, store=store)
        out[slug] = p
    return out


def user_in(org_slug, username):
    u = get_user_model().objects.create_user(username, password="pw-123456!")
    Membership.objects.create(user=u, org=Org.objects.get(slug=org_slug), role="owner")
    return u


def test_commit_chain(films):
    p = films["film_a"]
    p.refresh_from_db()
    assert p.head_revision == 2
    assert [r.number for r in p.revisions.all()] == [2, 1]
    assert p.revisions.get(number=2).parent == 1
    assert list(files_at(p, 1)) == ["scenes/sc01/sc01.blend", "screenplay/screenplay.json"]
    assert list(files_at(p)) == ["scenes/sc01/sc01.blend"]


def test_stale_parent_is_rejected(films):
    with pytest.raises(HeadConflict):
        commit(films["film_a"], {}, "based on revision 1", "test", expected_parent=1)


def test_commit_refuses_blobs_not_in_s3(films, store):
    with pytest.raises(ValueError):
        commit(films["film_a"], {"x": "0" * 64}, "bad", "test", expected_parent=2, store=store)
    films["film_a"].refresh_from_db()
    assert films["film_a"].head_revision == 2                  # nothing half-written


@pytest.mark.django_db(transaction=True)
def test_concurrent_commits_serialize():
    """Two writers based on the same head: exactly one wins, thanks to the row lock."""
    o = Org.objects.create(slug="race", name="Race")
    p = Project.objects.create(slug="race_film", org=o, title="Race")
    commit(p, {}, "base", "t", None)
    results, barrier = [], threading.Barrier(2)

    def writer(i):
        barrier.wait()
        try:
            commit(Project.objects.get(pk="race_film"), {}, f"writer {i}", "t", expected_parent=1)
            results.append("ok")
        except HeadConflict:
            results.append("conflict")
        finally:
            connection.close()

    ts = [threading.Thread(target=writer, args=(i,)) for i in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == ["conflict", "ok"]
    p.refresh_from_db()
    assert p.head_revision == 2


def test_projects_are_scoped_to_org(films):
    c = APIClient()
    c.force_authenticate(user_in("alice-studio", "alice"))
    assert [p["slug"] for p in c.get("/api/projects/").json()] == ["film_a"]
    assert c.get("/api/projects/film_b/").status_code == 404
    assert c.get("/api/projects/film_b/files/").status_code == 404
    files = c.get("/api/projects/film_a/files/").json()
    assert files["revision"] == 2 and [f["path"] for f in files["files"]] == ["scenes/sc01/sc01.blend"]
    assert len(c.get("/api/projects/film_a/files/?rev=1").json()["files"]) == 2
    assert [r["number"] for r in c.get("/api/projects/film_a/revisions/").json()] == [2, 1]
    assert c.get("/api/projects/film_a/summary/").json()["areas"] == {"scenes": 1}


def test_login_csrf_logout_flow(films):
    user_in("bob-studio", "bob")
    c = APIClient(enforce_csrf_checks=True)
    assert c.get("/api/projects/").status_code == 403
    c.get("/api/auth/csrf/")
    token = c.cookies["csrftoken"].value
    assert c.post("/api/auth/login/", {"username": "bob", "password": "nope"}, format="json",
                  HTTP_X_CSRFTOKEN=token).status_code == 400
    r = c.post("/api/auth/login/", {"username": "bob", "password": "pw-123456!"}, format="json", HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 200 and r.json()["authenticated"] and r.json()["orgs"] == [{"slug": "bob-studio", "name": "Bob Studio"}]
    token = c.cookies["csrftoken"].value
    assert [p["slug"] for p in c.get("/api/projects/").json()] == ["film_b"]
    assert c.post("/api/auth/logout/", HTTP_X_CSRFTOKEN=token).status_code == 204
    assert c.get("/api/auth/me/").json() == {"authenticated": False, "username": None, "orgs": []}
