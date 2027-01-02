"""What changed: each shot's motion issues new or gone over the window, from the Scene sheets of its file at the
window's start and end. Report only."""
import datetime as dt
import json

from django.utils import timezone

from production.models import DerivedFile, Shot
from production.services import scene_inputs, scene_source
from projects.models import Revision
from projects.revisions import commit, files_at

from .test_continuity import scene1  # noqa: F401  (fixture)
from .test_production import setup, spawned, store  # noqa: F401  (fixtures)

V = "CHAR • Viktor"


def issue(kind, joint, frame, text):
    return {"kind": kind, "joint": joint, "frame": frame, "value": 1, "unit": "mm", "severity": "medium", "text": text}


SLIDE = issue("foot_slide", "L foot", 40, "left foot slides 14 mm at frame 40")
SLAP = issue("foot_slap", "R foot", 22, "right foot slaps down at frame 22")
SHUT = issue("mouth_shut_loud", "mouth", 60, "mouth shut on a loud sound, frames 60–70")


def test_what_changed_lists_motion_issues_new_and_gone_by_shot(scene1, store):
    c, p, sid = scene1

    def sheets(files, by_slug):
        for slug, motion in by_slug.items():
            DerivedFile.objects.get_or_create(project=p, source_hash=scene_source(scene_inputs(files, slug)), kind="sheet",
                                              defaults={"blob": store.put_bytes(json.dumps({"characters": [], "motion": motion}).encode())})

    p.refresh_from_db()
    files = files_at(p)
    slugs = ["sc01_sh010", "sc01_sh020", "sc01_sh030"]
    for i, slug in enumerate(slugs):
        Shot.objects.create(project=p, scene_id=sid, order=i, slug=slug, start=i * 2, end=i * 2 + 1, text_hash="x", status="approved")
    for slug in slugs[:2]:
        files[f"scenes/{slug}/{slug}.blend"] = store.put_bytes(slug.encode())
    commit(p, files, "shots", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    sheets(files_at(p), {"sc01_sh010": {V: {"issues": [SLIDE, SLAP]}}, "sc01_sh020": {V: {"issues": []}}})
    Revision.objects.filter(project=p).update(created=timezone.now() - dt.timedelta(days=3))
    assert c.get("/api/projects/poc/activity/").json()["motion"] == {"shots": [], "new": 0, "gone": 0}

    files = files_at(p)
    files.update({"scenes/sc01_sh010/sc01_sh010.blend": store.put_bytes(b"sh010 v2"),        # the slap fixed
                  "scenes/sc01_sh020/sc01_sh020.blend": store.put_bytes(b"sh020 v2"),        # lip synced, out of step
                  "scenes/sc01_sh030/sc01_sh030.blend": store.put_bytes(b"sh030")})          # its first file
    commit(p, files, "fixes", "t", expected_parent=p.head_revision, store=store)
    p.refresh_from_db()
    sheets(files_at(p), {"sc01_sh010": {V: {"issues": [SLIDE]}}, "sc01_sh020": {V: {"issues": [SHUT]}},
                         "sc01_sh030": {V: {"issues": [SLIDE]}, "CHAR • Mira": {"skipped": "no rig"}}})
    d = c.get("/api/projects/poc/activity/").json()
    m = {s["shot"]: s for s in d["motion"]["shots"]}
    assert list(m) == ["sc01_sh010", "sc01_sh020", "sc01_sh030"]                   # shot-list order
    assert m["sc01_sh010"]["new"] == [] and [i["kind"] for i in m["sc01_sh010"]["gone"]] == ["foot_slap"]
    assert [(i["kind"], i["character"], i["first_check"]) for i in m["sc01_sh020"]["new"]] == [("mouth_shut_loud", "Viktor", False)]
    assert [(i["kind"], i["first_check"]) for i in m["sc01_sh030"]["new"]] == [("foot_slide", True)]   # measured for the first time
    assert d["motion"]["new"] == 2 and d["motion"]["gone"] == 1 and d["counts"]["motion"] == 3
