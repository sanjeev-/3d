"""Character voices: data and UI plumbing (no real provider calls)."""
from django.core.files.uploadedfile import SimpleUploadedFile

from dolly_core.voices import provider
from production.services import inputs_for
from projects.revisions import files_at

from .test_production import setup, store  # noqa: F401  (fixtures)


def test_voice_kinds_recordings_and_readiness(setup, store):
    c, p, _ = setup
    v = c.get("/api/projects/poc/characters/viktor/voice/").json()
    assert v["voice"] is None and v["status"]["missing"] == ["a voice"]
    assert {x["name"]: x["connected"] for x in v["providers"]} == {"elevenlabs": False, "openai": False, "fake": True}
    assert c.get("/api/projects/poc/characters/nobody/voice/").status_code == 404
    assert c.put("/api/projects/poc/characters/viktor/voice/", {"voice": {"kind": "robot"}}, format="json").status_code == 400
    r = c.put("/api/projects/poc/characters/viktor/voice/", {"voice": {"kind": "synthetic", "provider": "elevenlabs", "voice_id": "v-42",
                                                                       "notes": "low, unhurried"}}, format="json").json()
    assert r["voice"]["voice_id"] == "v-42" and r["status"] == {"ready": False, "missing": ["ElevenLabs connected"]}
    p.refresh_from_db()
    rev = p.head_revision
    # recordings upload into the character's voice folder, one revision
    bad = c.post("/api/projects/poc/characters/viktor/voice/recordings/", {"files": [SimpleUploadedFile("notes.txt", b"x")]})
    assert bad.status_code == 400
    take = provider("fake").synthesize("Same again, please.", "me")
    r = c.post("/api/projects/poc/characters/viktor/voice/recordings/", {"files": [SimpleUploadedFile("take 1.wav", take)]})
    assert r.status_code == 201
    path = "characters/viktor/voice/take_1.wav"
    p.refresh_from_db()
    assert p.head_revision == rev + 1 and path in files_at(p) and r.json()["voice"]["recordings"] == [path]
    assert r.json()["files"] == [{"path": path, "hash": files_at(p)[path], "name": "take_1.wav"}]
    # convert: the recording re-voiced (needs provider + id + a recording); recorded drops the provider
    r = c.put("/api/projects/poc/characters/viktor/voice/", {"voice": {**r.json()["voice"], "kind": "converted", "provider": "fake"}},
              format="json").json()
    assert r["status"]["ready"] is True
    r = c.put("/api/projects/poc/characters/viktor/voice/", {"voice": {**r["voice"], "kind": "recorded"}}, format="json").json()
    assert r["voice"]["provider"] == "" and r["status"]["ready"]
    assert c.put("/api/projects/poc/characters/viktor/voice/", {"voice": {**r["voice"], "recordings": ["characters/viktor/voice/missing.wav"]}},
                 format="json").status_code == 400
    item = next(i for i in c.get("/api/projects/poc/characters/").json()["items"] if i["slug"] == "viktor")
    assert item["voice"]["kind"] == "recorded" and item["voice_status"]["ready"]
    # the spec form keeps the voice; recordings aren't shot or agent inputs
    c.put("/api/projects/poc/characters/viktor/spec/", {"spec": {"name": "Viktor", "hair": "grey"}}, format="json")
    assert c.get("/api/projects/poc/characters/viktor/voice/").json()["voice"]["recordings"] == [path]
    p.refresh_from_db()
    assert path not in inputs_for(files_at(p), "character", "viktor")
    # remove a recording: the file and its place in the voice
    r = c.post("/api/projects/poc/characters/viktor/voice/recordings/remove/", {"path": path}, format="json").json()
    assert r["voice"]["recordings"] == [] and r["status"]["missing"] == ["a recording"]
    p.refresh_from_db()
    assert path not in files_at(p)
