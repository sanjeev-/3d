"""Lip sync and a face take on the real sh010 (Viktor), with local Blender."""
import json
import shutil
import subprocess

import pytest

from dolly_worker.blender import SCRIPTS, run
from dolly_worker.performance import run_apply

from .test_agent import REPO, LocalStore, Recorder

ROOT = REPO / "scratch/dolly_import/poc_mystery_remake"
TARGET = "scenes/sh010/sh010.blend"
CSV = "scenes/sh010/mocap/take_3/MySlate_6_iPhone.csv"
WAV = "scenes/sh010/dialogue/viktor_dialogue.wav"
pytestmark = pytest.mark.skipif(not (ROOT / TARGET).exists(), reason="needs the staged POC import")

PROBE = """
import bpy, json, sys
coll = bpy.data.collections["CHAR • Viktor"]
out = {}
for o in coll.all_objects:
    k = o.data.shape_keys if o.type == "MESH" else None
    if k and "jawOpen" in k.key_blocks and k.animation_data and k.animation_data.action:
        a = k.animation_data.action
        fcs = list(getattr(a, "fcurves", []) or []) + [f for l in getattr(a, "layers", []) for st in l.strips for b in st.channelbags for f in b.fcurves]
        jaw = [f for f in fcs if f.data_path == 'key_blocks["jawOpen"].value']
        out[o.name] = max(kp.co.y for kp in jaw[0].keyframe_points) if jaw else None
ed = bpy.context.scene.sequence_editor
strips = list(getattr(ed, "strips", None) or ed.sequences) if ed else []
print("PROBE " + json.dumps({"jaw": out, "sounds": [s.name for s in strips if s.type == "SOUND"]}))
"""


@pytest.fixture
def shot(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = {p: store.put_file(ROOT / p)[0] for p in (TARGET, "settings/lounge/lounge.blend", CSV, WAV)}
    return store, inputs


def probe(store, inputs, new, tmp_path):
    root = tmp_path / "check"
    store.materialize(dict(inputs, **{TARGET: new}), root)
    (tmp_path / "probe.py").write_text(PROBE)
    out = run(root / TARGET, tmp_path / "probe.py")
    return json.loads(next(l for l in out.splitlines() if l.startswith("PROBE ")).split(" ", 1)[1])


def test_lipsync_keys_the_mouth_and_adds_the_audio(shot, tmp_path):
    store, inputs = shot
    words = [{"text": w, "start": 0.4 + i * 0.35, "end": 0.7 + i * 0.35} for i, w in enumerate("leave it on the table".split())]
    rec = Recorder()
    out = run_apply(reporter=rec, store=store, target=TARGET, inputs=inputs, kind="lipsync", character="CHAR • Viktor",
                    character_name="Viktor", start_frame=40, fps=24, words=words, audio=WAV, label="viktor_dialogue.wav")
    item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
    assert item["old"] == inputs[TARGET] and item["new"] != item["old"] and out["meshes"]
    got = probe(store, inputs, item["new"], tmp_path)
    assert any(v and v > 0.3 for v in got["jaw"].values()) and "Dialogue • viktor_dialogue.wav" in got["sounds"]
    voice = item["checks"]["lipsync"]["voice"]              # judged against the take's own audio
    assert voice["from"] == "audio" and voice["levels"] and voice["summary"]
    assert any(s.startswith("against the voice (its audio)") for s in item["steps"])


def _take(path, words, seconds=3.0, rate=16000):
    """A voiced buzz through each word, faint noise between: a take whose loudness follows ``words``."""
    import wave

    import numpy as np
    t = np.arange(int(seconds * rate)) / rate
    x = np.random.default_rng(1).normal(0, 0.002, len(t))
    for w in words:
        on = (t >= w["start"]) & (t < w["end"])
        x[on] += 0.5 * np.sin(2 * np.pi * 170 * t[on])
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def test_lipsync_is_checked_against_the_voice(shot, tmp_path):
    store, inputs = shot
    words = [{"text": w, "start": 0.3 + i * 0.5, "end": 0.75 + i * 0.5} for i, w in enumerate("leave it on the table".split())]
    take = tmp_path / "take.wav"
    _take(take, words)
    audio = "scenes/sh010/dialogue/test_take.wav"
    inputs = dict(inputs, **{audio: store.put_file(take)[0]})
    # the words as heard, then a transcript 0.6 s late: the jaw is made to follow the audio, and the card says where
    for shift in (0.0, 0.6):
        late = [dict(w, start=w["start"] + shift, end=w["end"] + shift) for w in words]
        rec = Recorder()
        run_apply(reporter=rec, store=store, target=TARGET, inputs=inputs, kind="lipsync", character="CHAR • Viktor",
                  character_name="Viktor", start_frame=40, fps=24, words=late, audio=audio, label="test_take.wav")
        item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
        voice = item["checks"]["lipsync"]["voice"]
        assert voice["from"] == "audio" and voice["ok"], (shift, voice)
        if shift:
            shut = [i for i in voice["followed"] if i["kind"] == "mouth_shut_loud"]
            assert shut and 45 <= shut[0]["frames"][0] <= 60, voice["followed"]    # the first word, from frame 40
            assert any(s.startswith("the jaw made to follow the audio on") for s in item["steps"])
            got = probe(store, inputs, item["new"], tmp_path)                        # and it's what was keyed
            assert any(v and v > 0.15 for v in got["jaw"].values())
        else:
            assert "followed" not in voice


def test_face_take_keys_all_channels_and_the_head(shot, tmp_path):
    store, inputs = shot
    rec = Recorder()
    out = run_apply(reporter=rec, store=store, target=TARGET, inputs=inputs, kind="face", character="CHAR • Viktor",
                    character_name="Viktor", start_frame=1, fps=24, csv=CSV, label="take 3")
    assert out["head"] and out["frames"] > 24 * 20 and out["meshes"]
    item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
    got = probe(store, inputs, item["new"], tmp_path)
    assert any(v and v > 0.2 for v in got["jaw"].values())


def test_the_shots_motion_check_judges_the_mouth_against_its_dialogue(shot, tmp_path):
    from dolly_worker.scene import _voices, motion_by_character
    store, inputs = shot
    words = [{"text": w, "start": 0.3 + i * 0.5, "end": 0.75 + i * 0.5} for i, w in enumerate("leave it on the table".split())]
    take, late = tmp_path / "take.wav", tmp_path / "late.wav"
    _take(take, words)
    _take(late, [dict(w, start=w["start"] + 0.6, end=w["end"] + 0.6) for w in words], seconds=3.6)
    audio = {"scenes/sh010/dialogue/test_take.wav": take, "scenes/sh010/dialogue/late_take.wav": late}
    inputs = dict(inputs, **{p: store.put_file(f)[0] for p, f in audio.items()})
    rec = Recorder()
    run_apply(reporter=rec, store=store, target=TARGET, inputs=inputs, kind="lipsync", character="CHAR • Viktor",
              character_name="Viktor", start_frame=40, fps=24, words=words, audio="scenes/sh010/dialogue/test_take.wav",
              label="test_take.wav")
    new = [d for k, d in rec.events if k == "proposal"][0]["items"][0]["new"]
    root = tmp_path / "shot"
    store.materialize(dict(inputs, **{TARGET: new}), root)
    sheet = {"frame_range": [30, 120], "characters": [{"collection": "CHAR • Viktor", "name": "Viktor"}]}
    for path, clean in (("scenes/sh010/dialogue/test_take.wav", True), ("scenes/sh010/dialogue/late_take.wav", False)):
        voices = _voices(root, {"CHAR • Viktor": [{"audio": path, "start_frame": 40}]})
        m = motion_by_character(Recorder(), root / TARGET, tmp_path / f"m_{clean}", sheet, voices)["CHAR • Viktor"]
        assert m["mouth"] and m["mouth"]["from"] == "audio" and m["mouth"]["ok"] == clean, (path, m["mouth"], m["issues"])
        if not clean:
            assert any(i["kind"] in ("mouth_shut_loud", "mouth_open_silent") for i in m["issues"])
    # no voice: the mouth isn't judged
    m = motion_by_character(Recorder(), root / TARGET, tmp_path / "m_none", sheet)["CHAR • Viktor"]
    assert not m.get("mouth")


def test_a_face_take_is_checked_against_its_own_audio(shot, tmp_path):
    """The take's keyed jaw against the take's audio: an audio loud where the jaw opens is in step; the same audio
    0.6 s late is named."""
    import wave

    import numpy as np
    from dolly_core import performance as perf
    store, inputs = shot
    jaw = np.asarray(perf.face_take_channels(ROOT / CSV, fps=24, gains=perf.DEFAULT_FACE_GAINS)["channels"]["jawOpen"])
    assert (jaw >= 0.15).mean() > 0.05 and (jaw <= 0.05).mean() > 0.05, "the take should talk: open and shut stretches"
    rate = 16000

    def take(path, shift_s):
        loud = np.repeat(jaw >= 0.15, rate // 24)
        k = int(shift_s * rate)
        loud = np.r_[np.zeros(k, bool), loud][:len(loud)]
        t = np.arange(len(loud)) / rate
        x = np.random.default_rng(2).normal(0, 0.002, len(t)) + np.where(loud, 0.5 * np.sin(2 * np.pi * 170 * t), 0.0)
        with wave.open(str(path), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())

    for shift, clean in ((0.0, True), (0.6, False)):
        wav = tmp_path / f"take_{shift}.wav"
        take(wav, shift)
        audio = f"scenes/sh010/performance/face/t/audio_{shift}.wav"
        ins = dict(inputs, **{audio: store.put_file(wav)[0]})
        rec = Recorder()
        run_apply(reporter=rec, store=store, target=TARGET, inputs=ins, kind="face", character="CHAR • Viktor",
                  character_name="Viktor", start_frame=1, fps=24, csv=CSV, audio=audio, label="take 3")
        item = [d for k, d in rec.events if k == "proposal"][0]["items"][0]
        v = item["checks"]["lipsync"]["voice"]
        assert v["from"] == "audio" and v["ok"] == clean, (shift, v["summary"])
        assert any(s.startswith("against the take's audio") for s in item["steps"])
