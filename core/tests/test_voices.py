import io
import wave

import pytest

from dolly_core import voices
from dolly_core.scenes import scene_inputs


def seconds(wav_bytes):
    with wave.open(io.BytesIO(wav_bytes)) as w:
        return w.getnframes() / w.getframerate()


def test_fake_provider_is_deterministic_and_follows_the_line():
    p = voices.provider("fake")
    a, b = p.synthesize("Tell me.", "mira"), p.synthesize("Tell me.", "mira")
    assert a == b and a[:4] == b"RIFF"
    assert seconds(p.synthesize("Please, delete it all with no chance of recovering it.", "mira")) > seconds(a)
    assert p.synthesize("Tell me.", "viktor") != a                      # another voice, another pitch
    with pytest.raises(ValueError):
        p.synthesize("  ", "mira")


def test_fake_conversion_keeps_the_recordings_timing():
    p = voices.provider("fake")
    take = p.synthesize("A recording of about two seconds", "me")
    out = p.convert(take, "mira")
    assert abs(seconds(out) - seconds(take)) < 0.01 and out != take
    with pytest.raises(ValueError, match="WAV"):
        p.convert(b"not audio", "mira")


def test_unconnected_providers_say_so():
    with pytest.raises(ValueError, match="ElevenLabs isn't connected"):
        voices.provider("elevenlabs")
    with pytest.raises(ValueError, match="Unknown"):
        voices.provider("nope")


def test_clean_voice_and_readiness():
    v = voices.clean_voice({"kind": "synthetic", "provider": "elevenlabs", "voice_id": " v1 ", "recordings": [], "extra": 1})
    assert v == {"kind": "synthetic", "provider": "elevenlabs", "voice_id": "v1", "recordings": [], "notes": ""}
    assert voices.readiness(v) == {"ready": False, "missing": ["ElevenLabs connected"]}
    rec = voices.clean_voice({"kind": "recorded", "provider": "fake", "voice_id": "x", "recordings": ["characters/m/voice/a.wav"] * 2},
                             "characters/m/voice/")
    assert rec["provider"] == "" and rec["recordings"] == ["characters/m/voice/a.wav"]      # no provider for own takes
    assert voices.readiness(rec)["ready"]
    assert voices.readiness({"kind": "converted", "provider": "fake", "voice_id": "", "recordings": []})["missing"] == ["a voice id", "a recording"]
    assert voices.readiness(None) == {"ready": False, "missing": ["a voice"]}
    for bad in ({"kind": "robot"}, {"kind": "recorded", "recordings": ["elsewhere/a.wav"]},
                {"kind": "recorded", "recordings": ["characters/m/voice/a.txt"]}, {"kind": "synthetic", "provider": "acme"}):
        with pytest.raises(ValueError):
            voices.clean_voice(bad, "characters/m/voice/")


def test_voice_recordings_are_not_shot_inputs():
    files = {"scenes/sh010/sh010.blend": "a", "characters/mira/mira.blend": "b", "characters/mira/character.json": "c",
             "characters/mira/voice/take1.wav": "d"}
    assert "characters/mira/voice/take1.wav" not in scene_inputs(files, "sh010")
    assert "characters/mira/mira.blend" in scene_inputs(files, "sh010")
