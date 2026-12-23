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


WORDS = [{"text": "Maybe", "start": 0.4, "end": 0.75}, {"text": "she", "start": 0.8, "end": 0.98},
         {"text": "missed", "start": 1.02, "end": 1.4}, {"text": "the", "start": 2.3, "end": 2.4},
         {"text": "boat", "start": 2.42, "end": 2.8}]


def test_every_closure_closes_on_its_sound():
    frames, ch = perf.lipsync_channels(WORDS, 24)
    r = perf.lipsync_report(WORDS, 24, ch)
    assert len(r["closures"]) == 4 and r["closed"] == 4                   # M, B (maybe), M (missed), B (boat)
    assert all(c["off_by"] is not None and c["off_by"] <= 1 for c in r["closures"])


def test_nothing_snaps_between_shapes():
    for words in (WORDS, [{"text": "papa", "start": 0.2, "end": 0.45}, {"text": "bob", "start": 0.46, "end": 0.6}]):
        _, ch = perf.lipsync_channels(words, 24)
        assert perf.lipsync_report(words, 24, ch)["max_step"] <= perf.MAX_STEP + 1e-6


def test_the_jaw_leads_the_lips():
    words = [{"text": "ah", "start": 1.0, "end": 1.4}]
    _, ch = perf.lipsync_channels(words, 48)
    first = lambda v: next(i for i, x in enumerate(v) if x > 0.1)
    assert first(ch["jawOpen"]) < first(ch["mouthLowerDownLeft"])


def test_tongue_consonants_take_the_vowels_around_them():
    words = [{"text": "Lala", "start": 0.5, "end": 1.1}]
    _, ch = perf.lipsync_channels(words, 24)
    middle = ch["jawOpen"][int(0.8 * 24) - 2:int(0.8 * 24) + 2]
    assert min(middle) > 0.2                                              # the L doesn't drop the jaw shut between the a's


def test_a_pause_relaxes_to_rest_without_snapping():
    _, ch = perf.lipsync_channels(WORDS, 24)
    pause = ch["jawOpen"][int(1.55 * 24):int(2.15 * 24)]
    assert max(pause[len(pause) // 3:]) < 0.02                            # at rest in the middle of the pause
    falling = ch["jawOpen"][int(1.3 * 24):int(1.7 * 24)]
    assert sum(1 for a, b in zip(falling, falling[1:]) if b < a) >= 3     # it eases there over several frames
