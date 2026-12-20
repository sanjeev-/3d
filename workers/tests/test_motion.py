"""Before/after videos of a proposed change (local Blender, a few frames)."""
import subprocess

import pytest

from dolly_worker.blender import BLENDER
from dolly_worker.motion import run_change_motion

from .test_agent import REPO, LocalStore, Recorder

BASE = REPO / "projects/common/assets/characters/base/base_male.blend"


@pytest.mark.skipif(not BASE.exists(), reason="needs the common base models")
def test_walk_before_and_after_videos(tmp_path):
    store = LocalStore(tmp_path / "blobs")
    h = store.put_file(BASE)[0]
    out = run_change_motion(reporter=Recorder(), store=store, target="style/base/male.blend",
                            inputs={"style/base/male.blend": h}, old=h, new=h, max_frames=4)
    assert out["before"] and out["after"]
    assert store.get_bytes(out["after"])[4:8] == b"ftyp"                # an MP4


def test_a_file_with_no_motion_has_no_videos(tmp_path):
    still = tmp_path / "still.blend"
    subprocess.run([BLENDER, "-b", "--factory-startup", "--python-expr",
                    f"import bpy; bpy.ops.wm.save_as_mainfile(filepath={str(still)!r})"], check=True, capture_output=True)
    store = LocalStore(tmp_path / "blobs")
    h = store.put_file(still)[0]
    out = run_change_motion(reporter=Recorder(), store=store, target="characters/x/x.blend",
                            inputs={"characters/x/x.blend": h}, old=h, new=h)
    assert out == {"before": "", "after": "", "none": True}
