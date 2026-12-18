import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DOLLY_BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")

SECRET_PREFIXES = ("AWS_", "ANTHROPIC_", "OPENAI_", "MODAL_TOKEN")


@pytest.fixture(autouse=True)
def no_real_secrets(monkeypatch):
    """Worker tests never see the shell's credentials (they'd otherwise leak into subprocess envs and test output)."""
    for k in list(os.environ):
        if k.startswith(SECRET_PREFIXES):
            monkeypatch.delenv(k, raising=False)
