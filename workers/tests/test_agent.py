"""Runs real headless Blender on a copy of Viktor. Slow-ish (~1 min)."""
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from dolly_worker.agent import run_agent_job, run_derive_job

REPO = Path(__file__).resolve().parents[2]
VIKTOR = REPO / "projects/poc_mystery_remake/assets/characters/viktor.blend"
pytestmark = pytest.mark.skipif(not VIKTOR.exists() or not Path(os.environ["DOLLY_BLENDER"]).exists(),
                                reason="needs the POC project and a local Blender")


class LocalStore:
    """Same interface the jobs use (materialize / put_file / put_bytes), backed by a folder."""
    def __init__(self, root):
        self.root = Path(root); self.root.mkdir(parents=True, exist_ok=True)

    def put_file(self, p):
        data = Path(p).read_bytes(); h = hashlib.sha256(data).hexdigest()
        new = not (self.root / h).exists()
        (self.root / h).write_bytes(data)
        return h, new

    def put_bytes(self, data):
        h = hashlib.sha256(data).hexdigest(); (self.root / h).write_bytes(data); return h

    def get_bytes(self, h):
        return (self.root / h).read_bytes()

    def get_file(self, h, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((self.root / h).read_bytes())

    def materialize(self, files, dest, paths=None):
        for p in (paths if paths is not None else files):
            (dest / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.root / files[p], dest / p)


class Recorder:
    def __init__(self): self.events = []
    def emit(self, event_type, /, **data): self.events.append((event_type, data))
    def heartbeat(self, message="", progress=None): self.emit("heartbeat", message=message, progress=progress)
    def inbox(self): return []


def test_scripted_agent_proposes_a_reviewed_change(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "must-not-leak")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak-either")
    store = LocalStore(tmp_path / "blobs")
    h, _ = store.put_file(VIKTOR)
    target = "characters/viktor/viktor.blend"
    steps = [
        ("inspect_file", {}),
        ("set_material_input", {"material": "Viktor brows", "node": "scene light shade", "input": "A", "value": "#aa2211"}),
        ("run_bpy", {"code": "import os\nprint('ENV', sorted(k for k in os.environ if 'KEY' in k or 'AWS' in k))\n"
                             "bpy.data.materials['Viktor hair strands'].diffuse_color = (0.8, 0.1, 0.1, 1)",
                     "why": "probe the environment and tint the strands' viewport colour"}),
        ("render_preview", {}),
    ]
    rec = Recorder()
    out = run_agent_job(reporter=rec, store=store, kind="character", target=target, inputs={target: h},
                        spec={"name": "Viktor"}, instructions="Make his brows auburn.",
                        provider={"kind": "scripted", "steps": steps, "summary": "Brows are auburn now."})
    assert out["changed"] and out["summary"] == "Brows are auburn now."
    proposals = [d for k, d in rec.events if k == "proposal"]
    assert len(proposals) == 1
    item = proposals[0]["items"][0]
    assert item["path"] == target and item["old"] == h and item["new"] != h
    assert (store.root / item["preview_before"]).exists() and (store.root / item["preview_after"]).exists()
    assert any("set Viktor brows" in s or "Viktor brows" in s for s in item["steps"])


def test_agent_scripts_cannot_see_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "must-not-leak")
    from dolly_worker.blender import Workspace
    store = LocalStore(tmp_path / "blobs"); h, _ = store.put_file(VIKTOR)
    root = tmp_path / "root"; store.materialize({"v.blend": h}, root)
    ws = Workspace(root, "v.blend")
    out = ws.run_bpy("import os\nprint('ENV', sorted(k for k in os.environ if 'KEY' in k or 'AWS' in k))", "probe")
    assert "ENV []" in out and "must-not-leak" not in out


def test_script_errors_are_reported_not_saved(tmp_path):
    from dolly_worker.blender import Workspace
    store = LocalStore(tmp_path / "blobs"); h, _ = store.put_file(VIKTOR)
    root = tmp_path / "root"; store.materialize({"v.blend": h}, root)
    ws = Workspace(root, "v.blend")
    out = ws.run_bpy("raise ValueError('nope')", "fail on purpose")
    assert "failed and nothing was saved" in out and "nope" in out
    assert not ws.changed


def test_derive_job(tmp_path):
    store = LocalStore(tmp_path / "blobs"); h, _ = store.put_file(VIKTOR)
    out = run_derive_job(reporter=Recorder(), store=store, target="characters/viktor/viktor.blend",
                         inputs={"characters/viktor/viktor.blend": h}, kind="character")
    assert out["source"] == h
    info = json.loads((store.root / out["inspect"]).read_bytes())
    assert any(m["name"] == "Viktor brows" for m in info["materials"])
    assert (store.root / out["preview"]).read_bytes()[:4] == b"\x89PNG"


def test_reporter_accepts_any_data_keys(monkeypatch):
    """Regression: job(job_id, kind=...) crashed with 'multiple values for argument kind' on Modal."""
    import dolly_worker.events as ev
    sent = []
    class FakeSQS:
        def send_message(self, **kw): sent.append(kw)
    monkeypatch.setenv("DOLLY_EVENTS_QUEUE", "q"); monkeypatch.setenv("DOLLY_BUCKET", "b"); monkeypatch.setenv("DOLLY_PREFIX", "p/")
    monkeypatch.setattr("boto3.client", lambda name, **k: FakeSQS())
    r = ev.Reporter("job-x")
    r.emit("started", kind="character", type="weird", target="characters/viktor")
    body = json.loads(sent[0]["MessageBody"])
    assert body["type"] == "started" and body["data"]["kind"] == "character" and body["data"]["type"] == "weird"


SCENE_ROOT = REPO / "scratch/dolly_import/poc_mystery_remake"


@pytest.mark.skipif(not (SCENE_ROOT / "scenes/sh010/sh010.blend").exists(), reason="needs the staged POC import")
def test_scene_job_makes_sheet_draft_and_thumbnail(tmp_path):
    from dolly_worker.scene import run_scene_job
    store = LocalStore(tmp_path / "blobs")
    inputs = {}
    for rel in ("scenes/sh010/sh010.blend", "settings/lounge/lounge.blend"):
        inputs[rel] = store.put_file(SCENE_ROOT / rel)[0]
    out = run_scene_job(reporter=Recorder(), store=store, target="scenes/sh010/sh010.blend", inputs=inputs, source="src-1")
    sheet = json.loads((store.root / out["sheet"]).read_bytes())
    assert out["source"] == "src-1" and out["cameras"] == 1 and out["characters"] == ["Viktor"]
    assert sheet["shots"][0]["implicit"] and sheet["cameras"][0]["lens"] == 70.0
    assert (store.root / out["glb"]).read_bytes()[:4] == b"glTF"
    assert out["thumb"] and (store.root / out["thumb"]).read_bytes()[:4] == b"\x89PNG"
