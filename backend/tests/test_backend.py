import boto3
import pytest
from django.contrib.auth import get_user_model
from moto import mock_aws
from rest_framework.test import APIClient

from accounts.models import Membership, Org
from dolly_core.storage import Store
from projects.models import Project, RevisionFile
from projects.reindex import reindex


@pytest.fixture
def store():
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="dolly-test-bucket")
        st = Store(s3, "dolly-test-bucket", "t/")
        for pid, org in [("film_a", "alice-studio"), ("film_b", "bob-studio")]:
            h = st.put_bytes(f"{pid} scene".encode())
            st.commit(pid, {"scenes/sc01/sc01.blend": h, "screenplay/screenplay.json": st.put_bytes(b"{}")}, "import")
            st.commit(pid, {"scenes/sc01/sc01.blend": st.put_bytes(b"v2")}, "edit", expected_parent=1)
            st.write_info(pid, {"org": org, "title": pid.replace("_", " ").title()})
        yield st


def user_in(org_slug, username):
    u = get_user_model().objects.create_user(username, password="pw-123456!")
    Membership.objects.create(user=u, org=Org.objects.get(slug=org_slug), role="owner")
    return u


@pytest.mark.django_db
def test_reindex_builds_and_is_idempotent(store):
    s1 = reindex(store, log=lambda *_: None)
    assert s1 == {"projects": 2, "revisions": 4, "files": 6}
    assert Project.objects.get(slug="film_a").org.slug == "alice-studio"
    assert Project.objects.get(slug="film_a").head_revision == 2
    assert RevisionFile.objects.filter(revision__project_id="film_a", revision__number=1, area="scenes").count() == 1
    assert reindex(store, log=lambda *_: None) == {"projects": 2, "revisions": 0, "files": 0}


@pytest.mark.django_db
def test_rebuild_from_scratch_matches(store):
    reindex(store, log=lambda *_: None)
    before = sorted(RevisionFile.objects.values_list("revision__project_id", "revision__number", "path", "sha256"))
    Project.objects.all().delete()
    reindex(store, log=lambda *_: None)
    after = sorted(RevisionFile.objects.values_list("revision__project_id", "revision__number", "path", "sha256"))
    assert before == after


@pytest.mark.django_db
def test_projects_are_scoped_to_org(store):
    reindex(store, log=lambda *_: None)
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


@pytest.mark.django_db
def test_login_csrf_logout_flow(store):
    reindex(store, log=lambda *_: None)
    user_in("bob-studio", "bob")
    c = APIClient(enforce_csrf_checks=True)
    assert c.get("/api/projects/").status_code == 403                    # not logged in
    c.get("/api/auth/csrf/")
    token = c.cookies["csrftoken"].value
    assert c.post("/api/auth/login/", {"username": "bob", "password": "nope"}, format="json",
                  HTTP_X_CSRFTOKEN=token).status_code == 400
    r = c.post("/api/auth/login/", {"username": "bob", "password": "pw-123456!"}, format="json", HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 200 and r.json()["orgs"] == [{"slug": "bob-studio", "name": "Bob Studio"}]
    token = c.cookies["csrftoken"].value                                   # rotated on login
    assert [p["slug"] for p in c.get("/api/projects/").json()] == ["film_b"]
    assert c.post("/api/auth/logout/", HTTP_X_CSRFTOKEN=token).status_code == 204
    assert c.get("/api/auth/me/").status_code == 403
