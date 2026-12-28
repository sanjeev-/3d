"""What changed since yesterday: revisions, approvals, renders, agent work and script imports."""
import datetime as dt

from django.utils import timezone

from changes.models import Changeset, ChangesetItem
from jobs.models import Job
from production.models import Render
from projects.models import Revision
from projects.revisions import commit, files_at

from .test_production import setup, store  # noqa: F401  (fixtures)


def test_activity_since_yesterday(setup, store):
    c, p, u = setup
    old = timezone.now() - dt.timedelta(days=3)
    Revision.objects.filter(project=p).update(created=old)                 # revision 1 is old news
    p.refresh_from_db()
    commit(p, dict(files_at(p), **{"characters/viktor/character.json": store.put_bytes(b"{}")}), "Edit Viktor", "w",
           expected_parent=p.head_revision, store=store)
    agent = Job.objects.create(project=p, type="agent.character", target="characters/viktor", status="waiting_approval",
                               finished=timezone.now(), last_message="Straightened the knees", cost_usd="0.21")
    Job.objects.create(project=p, type="derive.preview", target="characters/viktor", status="done", finished=timezone.now())
    Job.objects.create(project=p, type="agent.setting", target="settings/lounge", status="done", finished=old)
    cs = Changeset.objects.create(project=p, job=agent, target="characters/viktor")
    ChangesetItem.objects.create(changeset=cs, path="characters/viktor/viktor.blend", old_hash="a", new_hash="b", summary="Knees\nmore",
                                 state="approved", decided_by=u, decided_at=timezone.now())
    ChangesetItem.objects.create(changeset=cs, path="x", old_hash="a", new_hash="c", state="pending")
    Render.objects.create(project=p, shot="sh010", quality="preview", source="s", first=1, last=2, outputs={"mp4": "m", "poster": "pp"})
    d = c.get("/api/projects/poc/activity/").json()
    assert d["hours"] == 24 and [r["message"] for r in d["revisions"]] == ["Edit Viktor"]
    assert d["approvals"] == [{"kind": "change", "what": "Knees", "target": "characters/viktor", "state": "approved", "by": "w",
                               "at": d["approvals"][0]["at"]}]
    assert [w["type"] for w in d["work"]] == ["agent.character"] and d["work"][0]["waiting"] and d["waiting_approval"] == 1
    assert d["renders"][0]["shot"] == "sh010" and d["renders"][0]["status"] == "done"
    assert d["counts"] == {"revisions": 1, "approvals": 1, "renders": 1, "work": 1, "imports": 0, "reviews": 0}
    week = c.get("/api/projects/poc/activity/?hours=168").json()
    assert week["counts"]["revisions"] == 2 and week["counts"]["work"] == 2
    assert c.get("/api/projects/poc/activity/?hours=abc").status_code == 400
    assert c.get("/api/projects/poc/activity/?hours=99999").json()["hours"] == 720
    c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json")
    imp = c.get("/api/projects/poc/activity/").json()["imports"]
    assert len(imp) == 1 and imp[0]["source"].endswith(".scriv") and imp[0]["summary"]
