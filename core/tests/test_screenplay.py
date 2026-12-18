"""Against the real POC project in the repo: the .scriv and its Final Draft export (the answer key)."""
import re
import shutil
from pathlib import Path

import pytest

from dolly_core.screenplay import rtf
from dolly_core.screenplay.model import (cue_name, element_diff, match_scenes, parse_heading, read_fdx, read_scriv,
                                         script_documents, to_fountain)

REPO = Path(__file__).resolve().parents[2]
SCRIV = REPO / "projects/poc_mystery_remake/script/POC_Mystery_Reshoot.scriv"
FDX = REPO / "projects/poc_mystery_remake/script/exports/POC_Mystery_Reshoot.fdx"
pytestmark = pytest.mark.skipif(not SCRIV.exists(), reason="POC project not present")
norm = lambda s: re.sub(r"\s+", " ", s.replace("’", "'")).strip()


def test_scriv_matches_fdx_exactly():
    ours, ref = read_scriv(SCRIV), read_fdx(FDX)
    assert [(e.type, norm(e.text)) for e in ours.elements] == [(e.type, norm(e.text)) for e in ref.elements]
    assert len(ours.elements) == 129 and len(ours.scenes) == 5


def test_scenes_characters_and_headings():
    sp = read_scriv(SCRIV)
    assert sp.scenes[0].heading == "INT. PRIVATE CLUB - LOUNGE - NIGHT"
    assert parse_heading(sp.scenes[0].heading) == {"int_ext": "INT", "location": "PRIVATE CLUB - LOUNGE", "time": "NIGHT"}
    assert "VIKTOR" in sp.scenes[0].characters and all("CONT" not in c for c in sp.scenes[0].characters)
    assert cue_name("VIKTOR (CONT'D)") == "VIKTOR" and cue_name("Mira (V.O.)") == "MIRA"
    lints = [l for e in sp.elements for l in e.lint]
    assert any("formatted as a shot" in l for l in lints)


def test_parse_heading_variants():
    assert parse_heading("EXT. ROOFTOP - DAY") == {"int_ext": "EXT", "location": "ROOFTOP", "time": "DAY"}
    assert parse_heading("INT./EXT. CAR - MOVING")["int_ext"] == "INT/EXT"
    assert parse_heading("INT. HALL")["time"] == ""


def test_fountain_export():
    f = to_fountain(read_scriv(SCRIV))
    assert f.startswith("Title: POC Mystery Reshoot\n")
    assert "\nINT. PRIVATE CLUB - LOUNGE - NIGHT\n" in f
    assert "\n!MEDIUM WIDE - DOWN THE HALLWAY\n" in f      # shots forced so they stay shots, not character cues
    assert "\nVIKTOR\nAgreed.\n" in f


def test_reimport_keeps_scene_identity_and_finds_the_edit(tmp_path):
    before = read_scriv(SCRIV)
    copy = tmp_path / "Edited.scriv"
    shutil.copytree(SCRIV, copy)
    doc = script_documents(copy)[0]["path"]
    text = doc.read_text(encoding="latin-1")
    target = rtf.scenes(rtf.elements(text))[1]
    new = [{"type": e["type"], "text": e["text"]} for e in target["elements"]]
    new[2]["text"] = "YURIY steps out of the men’s bathroom, drying his hands."
    doc.write_text(rtf.splice_scene(text, target, new), encoding="latin-1")
    after = read_scriv(copy)
    old = [{"heading": s.heading, "text": s.text, "order": i} for i, s in enumerate(before.scenes)]
    assert match_scenes(old, after.scenes) == [0, 1, 2, 3, 4]
    changed = [i for i, s in enumerate(after.scenes) if s.hash != before.scenes[i].hash]
    assert changed == [1]
    ops = element_diff([{"type": e.type, "text": e.text} for e in before.scenes[1].elements], after.scenes[1].elements)
    assert [o["op"] for o in ops if o["op"] != "equal"] == ["replace"]


def test_matching_follows_reordered_and_new_scenes():
    sp = read_scriv(SCRIV)
    old = [{"heading": s.heading, "text": s.text, "order": i} for i, s in enumerate(sp.scenes)]
    reordered = [sp.scenes[2], sp.scenes[0], sp.scenes[1], sp.scenes[4], sp.scenes[3]]
    assert match_scenes(old, reordered) == [2, 0, 1, 4, 3]
    from dolly_core.screenplay.model import Element, Scene
    brand_new = Scene("EXT. ROOFTOP - DAY", [Element("scene_heading", "EXT. ROOFTOP - DAY"), Element("action", "Wind.")])
    assert match_scenes(old, sp.scenes[:2] + [brand_new]) == [0, 1, None]
