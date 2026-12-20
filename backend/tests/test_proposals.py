"""Proposals from the script: characters and sets the script needs, quoted from it, created only on approval."""
import pytest

from production.models import DismissedProposal
from production.proposals import character_proposals, introductions, set_proposals, spec_from_proposal
from projects.revisions import files_at
from tests.test_production import SCRIV, setup, store  # noqa: F401  (fixtures)


def scene(order, heading, location, time, *els):
    return {"order": order, "heading": heading, "location": location, "time_of_day": time,
            "elements": [{"type": t, "text": x} for t, x in els]}


SCENES = [
    scene(0, "INT. CLUB - LOUNGE - NIGHT", "CLUB - LOUNGE", "NIGHT",
          ("action", "Viktor (50s) sprawls on a leather chair, arms spread across both rests."),
          ("action", "He looks up at a waiter (O.S.) who has approached."),
          ("character", "VIKTOR"), ("dialogue", "Same again, please."),
          ("action", "MIRA (40s, cautious, expensive coat) sits. Viktor nods to Mira."),
          ("character", "MIRA"), ("dialogue", "Tell me.")),
    scene(1, "INT. CLUB - HALLWAY - NIGHT", "CLUB - HALLWAY", "NIGHT",
          ("action", "YURIY (40s, male, sweater vest) leaves the bathroom."),
          ("action", "Mira passes Yuriy without a word.")),
    scene(2, "INT. CLUB - HALLWAY - DAY", "CLUB - HALLWAY", "DAY",
          ("action", "Empty. A mop leans on the wall (CONT'D).")),
]
CUES = [{"name": "VIKTOR", "scenes": [0]}, {"name": "MIRA", "scenes": [0]}, {"name": "FIGURE", "scenes": [0]}]


def test_introductions_find_described_people_only():
    intros = introductions(SCENES)
    assert set(intros) == {"VIKTOR", "MIRA", "YURIY"}                 # not the waiter (O.S.), not the mop (CONT'D)
    assert intros["MIRA"]["description"] == "40s, cautious, expensive coat" and intros["YURIY"]["scene"] == 1


def test_character_proposals_quote_the_script():
    props = {p["name"]: p for p in character_proposals([{"slug": "viktor", "name": "Viktor", "aliases": []}], SCENES, CUES)}
    assert set(props) == {"MIRA", "FIGURE", "YURIY"}                  # Viktor exists; Yuriy never speaks but is introduced
    mira = props["MIRA"]
    assert mira["source"] == "cue" and mira["description"] == "40s, cautious, expensive coat"
    assert [q["text"] for q in mira["quotes"]] == ["MIRA (40s, cautious, expensive coat) sits. Viktor nods to Mira.",
                                                  "Mira passes Yuriy without a word."]      # introduction first, no repeats
    assert props["YURIY"]["source"] == "action" and props["YURIY"]["scenes"] == [1]
    assert props["FIGURE"]["quotes"] == [] and props["FIGURE"]["description"] == ""


def test_set_proposals_quote_headings_and_first_action():
    props = set_proposals([{"slug": "lounge", "name": "Lounge", "aliases": []}], SCENES,
                          [{"name": "CLUB - LOUNGE", "scenes": [0]}, {"name": "CLUB - HALLWAY", "scenes": [1, 2]}])
    assert [p["name"] for p in props] == ["CLUB - HALLWAY"]
    h = props[0]
    assert h["headings"] == ["INT. CLUB - HALLWAY - NIGHT", "INT. CLUB - HALLWAY - DAY"] and h["times"] == ["DAY", "NIGHT"]
    assert h["quotes"] == [{"scene": 1, "text": "YURIY (40s, male, sweater vest) leaves the bathroom."}]


def test_spec_from_proposal_adds_nothing_of_its_own():
    s = spec_from_proposal("character", {"name": "FIGURE", "scenes": [0], "source": "cue", "description": "", "quotes": []})
    assert s["name"] == "Figure" and s["aliases"] == [] and s["summary"] == ""
    assert "doesn't describe" in s["notes"]                            # says so instead of guessing
    s = spec_from_proposal("setting", {"name": "CLUB - HALLWAY", "scenes": [1, 2], "source": "heading", "description": "",
                                       "quotes": [], "headings": ["INT. CLUB - HALLWAY - NIGHT"]})
    assert s["name"] == "Hallway" and s["aliases"] == ["CLUB - HALLWAY"] and s["script"]["headings"]


@pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")
def test_approve_and_dismiss_proposals(setup, store):
    c, p, _ = setup
    c.post("/api/projects/poc/screenplay/import/", {"source": "project"}, format="json")
    p.refresh_from_db()
    head = p.head_revision
    d = c.get("/api/projects/poc/characters/").json()["script"]
    names = [x["name"] for x in d["proposals"]]
    assert names[:2] == ["FEMALE FIGURE", "MIRA"] and {"YURIY", "ANNA"} <= set(names)
    assert "VIKTOR" not in names and d["dismissed"] == []
    p.refresh_from_db()
    assert p.head_revision == head                                     # listing proposals creates nothing

    assert c.post("/api/projects/poc/characters/proposals/yuriy/dismiss/").status_code == 201
    d = c.get("/api/projects/poc/characters/").json()["script"]
    assert "YURIY" not in [x["name"] for x in d["proposals"]] and d["dismissed"][0]["name"] == "YURIY"
    assert c.delete("/api/projects/poc/characters/proposals/yuriy/dismiss/").status_code == 204
    assert "YURIY" in [x["name"] for x in c.get("/api/projects/poc/characters/").json()["script"]["proposals"]]

    r = c.post("/api/projects/poc/characters/proposals/mira/approve/")
    assert r.status_code == 201 and r.json()["slug"] == "mira"
    p.refresh_from_db()
    files = files_at(p)
    assert "characters/mira/character.json" in files and not any(f.startswith("characters/mira/") and f.endswith(".blend") for f in files)
    mira = next(i for i in c.get("/api/projects/poc/characters/").json()["items"] if i["slug"] == "mira")
    assert mira["spec"]["summary"] == "40s, cautious, expensive coat" and mira["spec"]["script"]["quotes"]
    assert mira["in_script"]["scenes"] == [0, 4]
    assert c.post("/api/projects/poc/characters/proposals/mira/approve/").status_code == 404   # no longer proposed

    # the spec form keeps what it doesn't edit (the script's quotes, a base, an approved look)
    spec = {k: v for k, v in mira["spec"].items() if k != "script"}
    c.put("/api/projects/poc/characters/mira/spec/", {"spec": {**spec, "hair": "dark bob"}}, format="json")
    mira = next(i for i in c.get("/api/projects/poc/characters/").json()["items"] if i["slug"] == "mira")
    assert mira["spec"]["hair"] == "dark bob" and mira["spec"]["script"]["quotes"]

    s = c.get("/api/projects/poc/sets/").json()["script"]["proposals"]
    hall = next(x for x in s if x["name"] == "PRIVATE CLUB - BATHROOM HALLWAY")
    r = c.post(f"/api/projects/poc/sets/proposals/{hall['key']}/approve/")
    assert r.status_code == 201 and r.json()["slug"] == "bathroom_hallway"
    sets = c.get("/api/projects/poc/sets/").json()
    assert hall["name"] not in [x["name"] for x in sets["script"]["proposals"]]   # its alias matches the heading
    assert DismissedProposal.objects.count() == 0
