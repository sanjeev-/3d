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
    assert d["counts"] == {"revisions": 1, "approvals": 1, "renders": 1, "work": 1, "imports": 0, "reviews": 0, "dialogue": 0, "continuity": 0,
                           "motion": 0}
    week = c.get("/api/projects/poc/activity/?hours=168").json()
    assert week["counts"]["revisions"] == 2 and week["counts"]["work"] == 2
    assert c.get("/api/projects/poc/activity/?hours=abc").status_code == 400
    assert c.get("/api/projects/poc/activity/?hours=99999").json()["hours"] == 720
    c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json")
    imp = c.get("/api/projects/poc/activity/").json()["imports"]
    assert len(imp) == 1 and imp[0]["source"].endswith(".scriv") and imp[0]["summary"]


def test_a_script_import_says_which_scenes_and_shots_it_touched(setup, store):
    from dolly_core.screenplay.model import Element as E, Scene, Screenplay
    from dolly_core.shots import range_hash
    from production.models import Shot
    from screenplay.services import record_import
    from .test_dialogue import script
    c, p, u = setup
    first = record_import(p, script(), revision=p.head_revision, origin="test", user=u)
    sc1 = first.scenes.order_by("order").first()
    els = [{"type": e.type, "text": e.text} for e in sc1.elements.order_by("order")]
    for i, (a, b) in enumerate(((0, 6), (7, 10))):
        Shot.objects.create(project=p, scene_id=sc1.dolly_id, order=i, slug=f"sh0{i + 1}0", start=a, end=b,
                            text_hash=range_hash(els, a, b), status="approved")
    old = script()
    s1 = old.scenes[0]
    s1.elements[-1] = E("dialogue", "Please, now.")                    # a line in sh020's range
    new = Screenplay(title="T", scenes=[s1, Scene("INT. CAR - NIGHT", [E("scene_heading", "INT. CAR - NIGHT"), E("action", "Rain on the glass.")])])
    record_import(p, new, revision=p.head_revision, origin="test", user=u)
    imp = c.get("/api/projects/poc/activity/").json()["imports"]
    assert len(imp) == 2 and imp[1]["scenes"] == []                    # the first import: nothing to compare with
    sc = imp[0]["scenes"]
    assert [(x["change"], x["heading"]) for x in sc] == [("changed", "INT. LOUNGE - NIGHT"), ("added", "INT. CAR - NIGHT"),
                                                         ("removed", "EXT. STREET - DAY")]
    assert sc[0]["shots"] == ["sh020"] and sc[1]["shots"] == [] and sc[2]["shots"] == []
