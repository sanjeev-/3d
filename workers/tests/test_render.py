"""Rendering a few frames of the real sh010 locally (EEVEE), then the MP4 and ProRes encodes."""
import json
import subprocess

import pytest

from dolly_worker.render import chunks, run_chunk, run_shot

from .test_agent import REPO, LocalStore, Recorder

ROOT = REPO / "scratch/dolly_import/poc_mystery_remake"
TARGET = "scenes/sh010/sh010.blend"
pytestmark = pytest.mark.skipif(not (ROOT / TARGET).exists(), reason="needs the staged POC import")


def test_chunks_cover_the_range_once():
    c = chunks(1, 571)
    assert c[0][0] == 1 and c[-1][1] == 571 and len(c) <= 8
    assert all(b + 1 == a for (_, b), (a, _) in zip(c, c[1:]))
    assert chunks(1, 10) == [(1, 10)]


def test_render_a_few_frames_and_encode_for_resolve(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    inputs = {p: store.put_file(ROOT / p)[0] for p in (TARGET, "settings/lounge/lounge.blend")}
    local = lambda spans: (run_chunk(store=store, target=TARGET, inputs=inputs, first=a, last=b, quality="preview") for a, b in spans)
    out = run_shot(reporter=Recorder(), store=store, target=TARGET, inputs=inputs, first=100, last=102, fps=24,
                   quality="preview", render_chunks=local)
    assert out["frames"] == 3 and out["mp4"] and out["mov"]
    mov = tmp_path / "r.mov"
    mov.write_bytes((store.root / out["mov"]).read_bytes())
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(mov)],
                                      capture_output=True, text=True).stdout)
    v = next(s for s in probe["streams"] if s["codec_type"] == "video")
    assert v["codec_name"] == "prores" and v["width"] == 960 and v["nb_frames"] == "3"
