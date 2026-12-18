import datetime as dt
import time

import boto3
import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from moto import mock_aws
from rest_framework.test import APIClient

from accounts.models import Membership, Org
from dolly_core.storage import Store
from jobs.models import Job
from jobs.services import apply_event, check_stuck, request_cancel, start_job
from projects.models import Project


@pytest.fixture
def project(db):
    o = Org.objects.create(slug="studio", name="Studio")
    return Project.objects.create(slug="film", org=o, title="Film")


def fake_spawn(app, fn, **kw):
    return "fc-fake-" + kw["job_id"]


def ev(job, seq, kind, ago=0, **data):
    return {"job_id": job.id, "seq": seq, "type": kind, "ts": time.time() - ago, "data": data}


def test_start_job_records_modal_call(project):
    j = start_job(project, "demo.sleep", params={"steps": 2}, spawn=fake_spawn)
    assert j.status == "queued" and j.modal_call_id == "fc-fake-" + j.id
    assert [e.type for e in j.events.all()] == ["queued"]


def test_start_job_failure_to_spawn_is_visible(project):
    def broken(*a, **k):
        raise RuntimeError("app not deployed")
    j = start_job(project, "demo.sleep", spawn=broken)
    assert j.status == "failed" and "app not deployed" in j.error


def test_unknown_job_type_is_rejected(project):
    with pytest.raises(ValueError):
        start_job(project, "agent.everything", spawn=fake_spawn)


def test_event_lifecycle_and_idempotence(project):
    j = start_job(project, "demo.sleep", spawn=fake_spawn)
    assert apply_event(ev(j, 1, "started"))
    assert apply_event(ev(j, 2, "heartbeat", message="step 1 of 2", progress=0.5))
    assert not apply_event(ev(j, 2, "heartbeat", message="dupe"))            # SQS redelivery
    j.refresh_from_db()
    assert (j.status, j.last_message, j.progress) == ("running", "step 1 of 2", 0.5)
    assert apply_event(ev(j, 3, "done", steps=2))
    assert apply_event(ev(j, 4, "heartbeat", message="late"))               # recorded, but doesn't reopen
    j.refresh_from_db()
    assert j.status == "done" and j.result == {"steps": 2}
    assert j.last_message != "late"
    assert [e.seq for e in j.events.filter(seq__gt=0)] == [1, 2, 3, 4]


def test_failed_event(project):
    j = start_job(project, "demo.sleep", spawn=fake_spawn)
    apply_event(ev(j, 1, "started"))
    apply_event(ev(j, 2, "failed", error="RuntimeError: boom"))
    j.refresh_from_db()
    assert j.status == "failed" and j.error == "RuntimeError: boom" and j.finished


@pytest.mark.parametrize("modal_state,expected", [("running", "stuck"), ("failed", "failed"), ("success", "stuck")])
def test_stuck_check(project, modal_state, expected):
    j = start_job(project, "demo.sleep", spawn=fake_spawn)
    apply_event(ev(j, 1, "started", ago=600))
    apply_event(ev(j, 2, "heartbeat", ago=400, message="step 1"))
    assert check_stuck(status_of=lambda cid: modal_state) == [j.id]
    j.refresh_from_db()
    assert j.status == expected
    # a heartbeat after being marked stuck brings it back
    if expected == "stuck":
        apply_event(ev(j, 3, "heartbeat", message="step 2"))
        j.refresh_from_db()
        assert j.status == "running"


def test_recent_heartbeat_is_not_stuck(project):
    j = start_job(project, "demo.sleep", spawn=fake_spawn)
    apply_event(ev(j, 1, "started", ago=30))
    assert check_stuck(status_of=lambda cid: "running") == []


def test_cancel_writes_inbox(project):
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="dolly-test-bucket")
        store = Store(s3, "dolly-test-bucket", "t/")
        j = start_job(project, "demo.sleep", spawn=fake_spawn)
        request_cancel(j, store)
        keys = [o["Key"] for o in s3.list_objects_v2(Bucket="dolly-test-bucket")["Contents"]]
        assert len(keys) == 1 and keys[0].startswith(f"t/jobs/{j.id}/inbox/")
        assert Job.objects.get(pk=j.id).cancel_requested


def test_jobs_api_is_org_scoped(project, monkeypatch):
    monkeypatch.setattr("jobs.services.modal_spawn", fake_spawn)     # overrides the conftest guard for this test
    other = Project.objects.create(slug="other", org=Org.objects.create(slug="else", name="Else"), title="Other")
    u = get_user_model().objects.create_user("ann", password="pw-123456!")
    Membership.objects.create(user=u, org=project.org, role="owner")
    c = APIClient()
    c.force_authenticate(u)
    r = c.post("/api/jobs/", {"project": "film", "type": "demo.sleep", "params": {"steps": 1}}, format="json")
    assert r.status_code == 201 and r.json()["status"] == "queued"
    assert c.post("/api/jobs/", {"project": "other", "type": "demo.sleep"}, format="json").status_code == 404
    start_job(other, "demo.sleep", spawn=fake_spawn)
    assert [j["project"] for j in c.get("/api/jobs/").json()] == ["film"]
    jid = r.json()["id"]
    assert [e["type"] for e in c.get(f"/api/jobs/{jid}/").json()["events"]] == ["queued"]
    assert c.post(f"/api/jobs/{jid}/retry/").json()["retry_of"] == jid


def test_queued_job_that_crashed_fails_within_a_minute(project, monkeypatch):
    monkeypatch.setattr("jobs.services.modal_error", lambda cid: "worker crashed: TypeError: boom")
    j = start_job(project, "demo.sleep", spawn=fake_spawn)
    Job.objects.filter(pk=j.pk).update(created=timezone.now() - dt.timedelta(seconds=90))
    assert check_stuck(status_of=lambda cid: "running") == []           # still starting: leave it alone
    assert check_stuck(status_of=lambda cid: "failed") == [j.id]
    j.refresh_from_db()
    assert j.status == "failed" and "TypeError: boom" in j.error
