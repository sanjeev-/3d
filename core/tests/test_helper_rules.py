"""The Mac helper's checkout and save rules, against a fake Dolly API (no network, no Blender): a copy you changed is
never overwritten, Dolly's newer version is fetched beside it, unchanged files aren't fetched again, and a save
names the version you opened so Dolly can refuse a stale one."""
import json
from pathlib import Path

import pytest

from dolly_core import helper


class FakeDolly:
    """Serves one project's files by hash and records saves. ``files``: {path: bytes}."""

    def __init__(self, files: dict[str, bytes]):
        self.blobs, self.files, self.saves, self.revision = {}, {}, [], 1
        self.set(files)

    def set(self, files):
        for p, data in files.items():
            h = helper.hashlib.sha256(data).hexdigest()
            self.blobs[h] = data
            self.files[p] = h

    def call(self, method, path, body=None):
        if method == "GET" and "checkout/" in path:
            want = path.split("path=", 1)[1]
            return 200, {"files": dict(self.files), "base": self.files[want], "revision": self.revision, "title": "POC",
                         "urls": {h: f"fake://{h}" for h in self.files.values()}}
        if method == "POST" and path.endswith("uploads/"):
            return 200, {"exists": True}
        if method == "POST" and path.endswith("save/"):
            self.saves.append(body)
            if self.files.get(body["path"]) != body["base"]:
                return 409, {"detail": "Dolly has a newer version"}
            self.files[body["path"]] = body["sha256"]
            self.revision += 1
            return 200, {"revision": self.revision}
        return 404, {"detail": "no such call"}


@pytest.fixture
def mac(tmp_path, monkeypatch):
    monkeypatch.setattr(helper, "WORKDIR", tmp_path / "Dolly")
    fetched = []

    def download(url, dest: Path):
        h = url.split("://", 1)[1]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(api.blobs[h])
        fetched.append(dest.name)

    monkeypatch.setattr(helper, "download", download)
    api = FakeDolly({"scenes/sh010/sh010.blend": b"shot v1", "characters/viktor/viktor.blend": b"viktor v1"})
    return api, tmp_path / "Dolly" / "poc", fetched


def test_first_checkout_fetches_everything_then_nothing(mac):
    api, root, fetched = mac
    r = helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    assert r["downloaded"] == 2 and not r["your_copy"] and r["kept"] is None
    assert (root / "scenes/sh010/sh010.blend").read_bytes() == b"shot v1"
    assert helper.checkout(api, "poc", "scenes/sh010/sh010.blend")["downloaded"] == 0       # unchanged: not fetched again
    api.set({"characters/viktor/viktor.blend": b"viktor v2"})
    r = helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    assert r["downloaded"] == 1 and fetched[-1] == "viktor.blend"                            # only what changed


def test_your_unsaved_copy_is_kept_when_dolly_has_not_moved(mac):
    api, root, _ = mac
    helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    (root / "scenes/sh010/sh010.blend").write_bytes(b"my edits")
    api.set({"characters/viktor/viktor.blend": b"viktor v2"})
    r = helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    assert r["your_copy"] and r["kept"] is None
    assert (root / "scenes/sh010/sh010.blend").read_bytes() == b"my edits"                    # never overwritten
    assert (root / "characters/viktor/viktor.blend").read_bytes() == b"viktor v2"             # its links still update


def test_your_copy_is_set_aside_when_dolly_has_a_newer_version(mac):
    api, root, _ = mac
    helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    (root / "scenes/sh010/sh010.blend").write_bytes(b"my edits")
    api.set({"scenes/sh010/sh010.blend": b"shot v2 from an approved change"})
    r = helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    kept = Path(r["kept"])
    assert kept.name.startswith("sh010.mine-") and kept.suffix == ".blend" and kept.read_bytes() == b"my edits"
    assert (root / "scenes/sh010/sh010.blend").read_bytes() == b"shot v2 from an approved change"
    state = json.loads((root / ".dolly/state.json").read_text())
    assert state["bases"]["scenes/sh010/sh010.blend"] == api.files["scenes/sh010/sh010.blend"]


def test_save_names_the_version_you_opened(mac):
    api, root, _ = mac
    f = root / "scenes/sh010/sh010.blend"
    with pytest.raises(RuntimeError, match="didn't open this file"):
        f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b"x")
        helper.save_back(api, str(f))
    helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    opened = api.files["scenes/sh010/sh010.blend"]
    f.write_bytes(b"shot v2 by hand")
    r = helper.save_back(api, str(f), "moved the camera")
    assert r["revision"] == 2 and api.saves[-1]["base"] == opened and api.saves[-1]["message"] == "moved the camera"
    f.write_bytes(b"shot v3 by hand")
    assert helper.save_back(api, str(f))["revision"] == 3                                    # the base moved with the save


def test_a_stale_save_is_refused_and_changes_nothing(mac):
    api, root, _ = mac
    helper.checkout(api, "poc", "scenes/sh010/sh010.blend")
    f = root / "scenes/sh010/sh010.blend"
    api.set({"scenes/sh010/sh010.blend": b"someone else's version"})
    f.write_bytes(b"my edits")
    r = helper.save_back(api, str(f))
    assert r["conflict"] and "newer" in r["detail"]
    state = json.loads((root / ".dolly/state.json").read_text())
    assert state["bases"]["scenes/sh010/sh010.blend"] != api.files["scenes/sh010/sh010.blend"]   # still the old base
