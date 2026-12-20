"""Character voices (VISION.md, "Voices and dialogue"): each character has one voice, of three kinds:

- ``synthetic``: an AI voice (a provider and its voice id);
- ``recorded``: an actor's or the filmmaker's own takes (``recordings``, project paths);
- ``converted``: a recording re-voiced by AI into the character's voice (a provider, a voice id, and recordings).

The voice lives in ``character.json`` under ``"voice"``. Providers sit behind one small interface so the worker that
makes dialogue can use any of them; no real provider is wired up yet, only ``fake`` (deterministic audio, for tests).
Dolly never writes or changes a line: a provider says the script's line as written, or re-voices your recording.
"""
from __future__ import annotations

import io
import math
import struct
import wave
from typing import Dict, Optional, Protocol

KINDS = ("synthetic", "recorded", "converted")
NEEDS_PROVIDER = ("synthetic", "converted")
NEEDS_RECORDINGS = ("recorded", "converted")
RECORDING_EXTS = (".wav", ".mp3", ".m4a", ".aac", ".aif", ".aiff", ".flac")
# providers Dolly knows by name; only those in PROVIDERS can be called
KNOWN_PROVIDERS = {"elevenlabs": "ElevenLabs", "openai": "OpenAI", "fake": "Fake (tests)"}


class VoiceProvider(Protocol):
    name: str

    def synthesize(self, text: str, voice_id: str) -> bytes:
        """The line, as written, in the voice: WAV bytes."""

    def convert(self, audio: bytes, voice_id: str) -> bytes:
        """A recording re-voiced into the voice, same timing: WAV bytes."""


def _wav(samples: list[float], rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in samples))
    return buf.getvalue()


class FakeProvider:
    """Deterministic and offline: a quiet tone whose pitch comes from the voice id and whose length follows the text
    (about 14 characters a second) or the recording. For tests and for trying the plumbing; never for a film."""
    name = "fake"
    rate = 8000

    def _tone(self, voice_id: str, seconds: float) -> bytes:
        hz = 110 + (sum(map(ord, voice_id or "x")) % 200)
        n = max(1, int(seconds * self.rate))
        return _wav([0.2 * math.sin(2 * math.pi * hz * i / self.rate) for i in range(n)], self.rate)

    def synthesize(self, text: str, voice_id: str) -> bytes:
        if not text.strip():
            raise ValueError("Nothing to say: the line is empty.")
        return self._tone(voice_id, max(0.3, len(text.strip()) / 14))

    def convert(self, audio: bytes, voice_id: str) -> bytes:
        try:
            with wave.open(io.BytesIO(audio)) as w:
                seconds = w.getnframes() / float(w.getframerate())
        except (wave.Error, EOFError) as e:
            raise ValueError(f"Not a WAV recording: {e}") from e
        return self._tone(voice_id, seconds)


PROVIDERS: Dict[str, VoiceProvider] = {"fake": FakeProvider()}


def provider(name: str) -> VoiceProvider:
    if name not in PROVIDERS:
        label = KNOWN_PROVIDERS.get(name)
        raise ValueError(f"{label} isn't connected yet." if label else f"Unknown voice provider {name!r}.")
    return PROVIDERS[name]


def clean_voice(data: dict, recordings_prefix: Optional[str] = None) -> dict:
    """Validate a voice from the UI. Raises ValueError with a message for the filmmaker. ``recordings_prefix``
    (e.g. ``characters/mira/voice/``): recordings must live there."""
    if not isinstance(data, dict):
        raise ValueError("A voice is an object.")
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValueError("Choose the voice's kind: synthetic, recorded, or recorded and converted.")
    prov = str(data.get("provider") or "").strip()
    voice_id = str(data.get("voice_id") or "").strip()[:200]
    if prov and prov not in KNOWN_PROVIDERS:
        raise ValueError(f"Unknown voice provider {prov!r}.")
    recs = data.get("recordings") or []
    if not isinstance(recs, list) or not all(isinstance(r, str) for r in recs):
        raise ValueError("Recordings are a list of project paths.")
    recs = list(dict.fromkeys(recs))
    if recordings_prefix and any(not r.startswith(recordings_prefix) for r in recs):
        raise ValueError(f"Recordings must be uploaded to {recordings_prefix}.")
    if any(not r.lower().endswith(RECORDING_EXTS) for r in recs):
        raise ValueError("Recordings are audio files (WAV, MP3, M4A, AAC, AIFF or FLAC).")
    return {"kind": kind, "provider": prov if kind in NEEDS_PROVIDER else "", "voice_id": voice_id if kind in NEEDS_PROVIDER else "",
            "recordings": recs, "notes": str(data.get("notes") or "")[:4000]}


def readiness(voice: Optional[dict]) -> dict:
    """What a voice still needs before dialogue can be made with it: {"ready": bool, "missing": [...]}."""
    if not voice:
        return {"ready": False, "missing": ["a voice"]}
    missing = []
    if voice.get("kind") in NEEDS_PROVIDER:
        if not voice.get("provider"):
            missing.append("a provider")
        elif voice["provider"] not in PROVIDERS:
            missing.append(f"{KNOWN_PROVIDERS.get(voice['provider'], voice['provider'])} connected")
        if not voice.get("voice_id"):
            missing.append("a voice id")
    if voice.get("kind") in NEEDS_RECORDINGS and not voice.get("recordings"):
        missing.append("a recording")
    return {"ready": not missing, "missing": missing}
