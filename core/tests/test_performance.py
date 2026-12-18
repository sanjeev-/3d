from pathlib import Path

import pytest

from dolly_core import performance as perf

REPO = Path(__file__).resolve().parents[2]
TAKE = REPO / "scratch/dolly_import/poc_mystery_remake/scenes/sh010/mocap/take_3/MySlate_6_iPhone.csv"


def test_align_words_to_script_lines():
    words = [{"text": w, "start": i * 0.4, "end": i * 0.4 + 0.3} for i, w in enumerate("leave it on the table please hmm".split())]
    lines = [{"element": 3, "speaker": "MIRA", "text": "Leave it."}, {"element": 5, "speaker": "VIKTOR", "text": "On the table, please."},
             {"element": 7, "speaker": "MIRA", "text": "Never mind."}]
    a = perf.align(words, lines)
    assert [l["matched"] for l in a["lines"]] == [1.0, 1.0, 0.0]
    assert a["lines"][1]["start"] == pytest.approx(0.8) and a["lines"][2]["start"] is None
    assert a["words"][-1]["element"] is None and a["words"][0]["element"] == 3


def test_lipsync_opens_on_vowels_and_closes_on_m():
    words = [{"text": "ma", "start": 0.5, "end": 0.9}, {"text": "mama", "start": 2.0, "end": 2.6}]
    frames, ch = perf.lipsync_channels(words, 24)
    assert frames > 60 and set(ch) == set(perf.MOUTH_CHANNELS)
    assert max(ch["jawOpen"][14:22]) > 0.3                     # "a" in ma
    assert max(ch["jawOpen"][27:44]) == 0                      # the pause rests
    assert max(ch["mouthPressLeft"][11:15]) > 0.2              # "m" presses the lips


@pytest.mark.skipif(not TAKE.exists(), reason="needs the sh010 take")
def test_face_take_channels_from_live_link_face():
    t = perf.face_take_channels(TAKE, fps=24, gains=perf.DEFAULT_FACE_GAINS)
    assert len(t["channels"]) == 52 and t["frames"] == len(t["channels"]["jawOpen"]) > 24 * 20
    assert t["head"] is not None and len(t["head"]) == t["frames"]    # this take tracked the head
    assert all(len(r) == 3 and len(r[0]) == 3 for r in t["head"][:5])
