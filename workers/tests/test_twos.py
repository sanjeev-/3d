"""Animate on twos: which frames are rendered and which drawing each frame shows (no Blender)."""
from dolly_worker.render import chunks, drawings, held, run_shot

from .test_agent import LocalStore, Recorder


def test_spans_start_on_drawings_and_frames_hold_the_one_before():
    for first, last in ((1, 571), (100, 147), (3, 50), (1, 1)):
        spans = chunks(first, last, step=2)
        assert spans[0][0] == first and spans[-1][1] == last
        assert all((a - first) % 2 == 0 for a, _ in spans)                 # every container starts on a drawing
        assert sorted(f for a, b in spans for f in drawings(a, b, 2)) == drawings(first, last, 2)
    assert len(drawings(1, 48, 2)) == 24 and drawings(1, 5, 2) == [1, 3, 5]
    assert held(1, 5, 2) == {1: 1, 2: 1, 3: 3, 4: 3, 5: 5} and held(1, 3) == {1: 1, 2: 2, 3: 3}
    assert chunks(1, 571) == chunks(1, 571, step=1)                         # on ones: unchanged


def test_run_shot_on_twos_asks_for_every_other_frame(tmp_path, monkeypatch):
    """The chunk renderer is faked; the encode is cut short, so only the plan is checked."""
    store = LocalStore(tmp_path / "blobs")
    asked = []

    def fake(spans, step=1):
        asked.append((spans, step))
        raise RuntimeError("stop here")
    try:
        run_shot(reporter=Recorder(), store=store, target="scenes/sh010/sh010.blend", inputs={}, first=1, last=48, fps=24,
                 quality="preview", render_chunks=fake, on_twos=True)
    except RuntimeError:
        pass
    assert asked == [([(1, 24), (25, 48)], 2)]
