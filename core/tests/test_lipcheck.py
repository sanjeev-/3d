"""Lip sync against the voice: a loud word with the jaw held shut is named, as is a mouth hanging open in silence; a
lip sync made from the same words is clean."""
import io
import wave

import numpy as np
import pytest

from dolly_core import lipcheck as lc
from dolly_core.performance import lipsync_channels

FPS = 24
WORDS = [{"text": "Every", "start": 0.30, "end": 0.62}, {"text": "minute", "start": 0.66, "end": 1.05},
         {"text": "counts,", "start": 1.10, "end": 1.55}, {"text": "Bob.", "start": 2.20, "end": 2.70}]


def wav(spans, seconds=3.2, rate=16000, width=2, chans=1, level=0.5, noise=0.002) -> bytes:
    """A take: a voiced buzz through each (start, end), faint room noise elsewhere."""
    t = np.arange(int(seconds * rate)) / rate
    rng = np.random.default_rng(3)
    x = rng.normal(0, noise, len(t))
    for a, b in spans:
        on = (t >= a) & (t < b)
        x[on] += level * np.sin(2 * np.pi * 180 * t[on]) * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t[on]) ** 2)
    x = np.clip(x, -1, 1)
    if chans > 1:
        x = np.repeat(x[:, None], chans, axis=1).ravel()
    if width == 2:
        raw = (x * 32767).astype("<i2").tobytes()
    elif width == 3:
        v = (x * (2**23 - 1)).astype(np.int32)
        raw = np.stack([v & 255, (v >> 8) & 255, (v >> 16) & 255], axis=1).astype(np.uint8).tobytes()
    else:
        raw = (x * (2**31 - 1)).astype("<i4").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(chans)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(raw)
    return buf.getvalue()


SPANS = [(w["start"], w["end"]) for w in WORDS]


@pytest.mark.parametrize("width,chans", [(2, 1), (3, 2), (4, 1)])
def test_loudness_reads_the_take(width, chans):
    v = lc.wav_loudness(wav(SPANS, width=width, chans=chans))
    assert v["hop"] == pytest.approx(0.01) and len(v["db"]) == 320
    db = np.asarray(v["db"])
    assert db[40:60].min() > -20 and db[180:215].max() < -40          # loud in "minute", quiet in the pause


def test_a_lip_sync_from_the_words_is_clean():
    n, ch = lipsync_channels(WORDS, FPS)
    for voice in (lc.wav_loudness(wav(SPANS)), lc.from_words(WORDS)):
        db = lc.per_frame(voice, FPS, n)
        r = lc.check(db, ch["jawOpen"], FPS, first=101)
        assert r["ok"], r["issues"]
        assert r["frames"] == [101, 100 + n] and r["loud_frames"] > 20
        assert lc.summary(r).startswith("the mouth moves with the voice")


def test_a_loud_word_with_the_jaw_shut_is_named():
    n, ch = lipsync_channels(WORDS, FPS)
    jaw = np.asarray(ch["jawOpen"])
    a, b = int(0.66 * FPS), int(1.05 * FPS)          # "minute" mimed with the mouth shut
    jaw[a:b + 1] = 0.0
    r = lc.check(lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n), jaw.tolist(), FPS, first=1)
    shut = [i for i in r["issues"] if i["kind"] == "mouth_shut_loud"]
    assert len(shut) == 1 and not r["ok"]
    f0, f1 = shut[0]["frames"]
    assert a + 1 <= f0 <= a + 3 and b - 1 <= f1 <= b + 2 and shut[0]["value"] >= 0.25
    assert shut[0]["text"].startswith(f"mouth shut on a loud sound, frames {f0}–{f1}")


def test_a_mouth_open_in_silence_is_named():
    n, ch = lipsync_channels(WORDS, FPS)
    jaw = np.asarray(ch["jawOpen"])
    a, b = int(1.7 * FPS), int(2.1 * FPS)            # agape through the pause before "Bob"
    jaw[a:b + 1] = 0.4
    r = lc.check(lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n), jaw.tolist(), FPS, first=1)
    hang = [i for i in r["issues"] if i["kind"] == "mouth_open_silent"]
    assert len(hang) == 1 and hang[0]["frames"][0] <= a + 2 and hang[0]["frames"][1] >= b - 1


def test_a_take_out_of_sync_is_named():
    n, ch = lipsync_channels(WORDS, FPS)
    late = [0.0] * 12 + ch["jawOpen"][:-12]             # the keys half a second behind the audio
    r = lc.check(lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n), late, FPS)
    assert not r["ok"] and {i["kind"] for i in r["issues"]} >= {"mouth_shut_loud"}


def test_short_closures_and_relaxing_arent_named():
    n, ch = lipsync_channels(WORDS, FPS)
    jaw = np.asarray(ch["jawOpen"])
    k = int(0.8 * FPS)
    jaw[k:k + 3] = 0.0                                   # an M held for three frames inside a loud word
    r = lc.check(lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n), jaw.tolist(), FPS)
    assert r["ok"], r["issues"]


def test_the_voice_lines_up_with_its_start_frame():
    voice = lc.from_words(WORDS)
    db = lc.per_frame(voice, FPS, 80, offset=10)
    assert db[:10] == [None] * 10                       # before the take starts: not known, not judged
    assert db[10 + int(0.4 * FPS)] == -20.0 and db[10 + int(1.9 * FPS)] == lc.SILENT_DB and db[-1] is None


def test_a_mouth_moving_outside_the_take_isnt_judged():
    n, ch = lipsync_channels(WORDS, FPS)
    rest = int(3.2 * FPS) - n                              # the take's own silence after its last word: shut
    jaw = [0.4] * 20 + ch["jawOpen"] + [0.0] * rest + [0.4] * 20   # talking before and after: other lines, not this take
    db = lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, len(jaw), offset=20)
    assert db[:20] == [None] * 20 and db[-19:] == [None] * 19
    r = lc.check(db, jaw, FPS)
    assert r["ok"], r["issues"]


def test_a_take_with_no_range_isnt_judged():
    flat = [-30.0] * 60
    r = lc.check(flat, [0.0] * 60, FPS)
    assert r["ok"] and r["skipped"] and lc.summary(r).startswith("not judged")


def test_the_motion_check_judges_the_mouth_against_the_voice():
    from dolly_core import motioncheck as mc
    n, ch = lipsync_channels(WORDS, FPS)
    hips = [[0.0, 0.0, 1.0]] * (n + 20)
    jaw = [0.0] * 20 + ch["jawOpen"]                      # the line starts at frame 21 of a clip from frame 1
    voice = dict(lc.from_words(WORDS), start=21)
    r = mc.check({"fps": FPS, "first": 1, "joints": {"hips": hips}, "mouth": {"jawOpen": jaw}, "voice": voice})
    assert r["mouth"]["ok"] and r["mouth"]["from"] == "words" and r["ok"], r["issues"]
    shut = list(jaw)
    shut[20 + int(0.66 * FPS):20 + int(1.05 * FPS) + 1] = [0.0] * (int(1.05 * FPS) - int(0.66 * FPS) + 1)
    r = mc.check({"fps": FPS, "first": 1, "joints": {"hips": hips}, "mouth": {"jawOpen": shut}, "voice": voice})
    i = next(x for x in r["issues"] if x["kind"] == "mouth_shut_loud")
    assert 36 <= i["frame"] <= 38 and "mouth shut on a loud sound" in r["summary"]
    assert "mouth against the voice (its words)" in mc.as_text(mc.compact(r))
    assert "mouth" not in mc.check({"fps": FPS, "first": 1, "joints": {"hips": hips}, "mouth": {"jawOpen": jaw}})


def test_takes_combine_into_one_voice_from_the_earliest():
    a = dict(lc.from_words([{"text": "one", "start": 0.0, "end": 0.5}]), start=11)
    b = dict(lc.from_words([{"text": "two", "start": 0.0, "end": 0.5}]), start=35)      # a second take, 1 s later
    v = lc.combine([b, a], FPS)
    assert v["start"] == 11 and v["from"] == "words"
    db = lc.per_frame(v, FPS, 60, offset=10)                # frame index 10 is the voice's t=0
    assert db[10] == -20.0 and db[34] == -20.0 and db[22] == lc.SILENT_DB and db[9] is None
    assert lc.combine([], FPS) is None


def test_a_jaw_shut_on_a_loud_word_is_opened_to_follow_the_voice():
    n, ch = lipsync_channels(WORDS, FPS)
    jaw = np.asarray(ch["jawOpen"])
    a, b = int(0.66 * FPS), int(1.05 * FPS)
    jaw[a:b + 1] = 0.0                                   # "minute" mimed shut
    db = lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n)
    new, fixed = lc.follow(db, jaw.tolist(), FPS)
    assert [i["kind"] for i in fixed] == ["mouth_shut_loud"]
    assert lc.check(db, new, FPS)["ok"]                  # it follows the voice now
    assert max(new[a:b + 1]) <= 0.8 * jaw.max() + 1e-3 and min(new[a + 2:b - 1]) > 0.15
    assert np.abs(np.diff(new)).max() <= 0.35 + 1e-6      # nothing snaps
    assert new[:a - 3] == [round(float(x), 4) for x in jaw[:a - 3]]   # the rest of the take untouched


def test_a_mouth_agape_in_silence_relaxes_and_closures_are_kept():
    n, ch = lipsync_channels(WORDS, FPS)
    jaw = np.asarray(ch["jawOpen"])
    a, b = int(1.7 * FPS), int(2.1 * FPS)
    jaw[a:b + 1] = 0.4
    db = lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n)
    keep = [a + 3]                                        # a closure frame (as if an M sat there)
    new, fixed = lc.follow(db, jaw.tolist(), FPS, keep=keep)
    assert [i["kind"] for i in fixed] == ["mouth_open_silent"] and lc.check(db, new, FPS)["ok"]
    assert new[a + 3] == 0.4                              # kept as it was


def test_a_clean_take_is_left_alone():
    n, ch = lipsync_channels(WORDS, FPS)
    db = lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n)
    new, fixed = lc.follow(db, ch["jawOpen"], FPS)
    assert fixed == [] and new == ch["jawOpen"]


def test_what_follow_changed_is_numbered_from_the_takes_start():
    n, ch = lipsync_channels(WORDS, FPS)
    jaw = np.asarray(ch["jawOpen"])
    a, b = int(0.66 * FPS), int(1.05 * FPS)
    jaw[a:b + 1] = 0.0
    db = lc.per_frame(lc.wav_loudness(wav(SPANS)), FPS, n)
    _, fixed = lc.follow(db, jaw.tolist(), FPS, first=40)
    f0, f1 = fixed[0]["frames"]
    assert 40 + a <= f0 <= 40 + a + 3 and fixed[0]["text"].startswith(f"mouth shut on a loud sound, frames {f0}–{f1}")
