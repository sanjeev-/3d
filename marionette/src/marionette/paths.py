"""
Studio folder layout: where shared and per-project files live.

Scripts should build paths from here instead of hardcoding absolute paths,
so the repo keeps working when it moves or is cloned elsewhere.

    from marionette.paths import COMMON, project

    poc = project("poc_mystery_remake")
    alley = COMMON.assets / "sets" / "hidden_alley" / "ph_hidden_alley.blend"
    out = poc.render_dir("sh010", version=3)

Set MARIONETTE_STUDIO_ROOT to point at a different checkout.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import List


def _find_root() -> Path:
    env = os.environ.get("MARIONETTE_STUDIO_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    # marionette/src/marionette/paths.py -> repo root is three levels above the package
    return Path(__file__).resolve().parents[3]


REPO_ROOT = _find_root()
PROJECTS_DIR = REPO_ROOT / "projects"

# "common" holds shared assets; it and "_"-prefixed folders are not projects.
COMMON_NAME = "common"


@dataclass(frozen=True)
class Project:
    """Paths inside one project folder (or common, which shares the asset layout)."""

    name: str

    @property
    def root(self) -> Path:
        return PROJECTS_DIR / self.name

    @property
    def is_common(self) -> bool:
        return self.name == COMMON_NAME

    @property
    def assets(self) -> Path:
        return self.root / "assets"

    @property
    def characters(self) -> Path:
        return self.assets / "characters"

    @property
    def sets(self) -> Path:
        return self.assets / "sets"

    @property
    def props(self) -> Path:
        return self.assets / "props"

    @property
    def reference(self) -> Path:
        return self.root / "reference"

    @property
    def mocap(self) -> Path:
        """Source performance videos; capture outputs belong under the shot."""
        return self.reference / "mocap"

    @property
    def audio(self) -> Path:
        return self.root / "audio"

    @property
    def script(self) -> Path:
        return self.root / "script"

    @property
    def storyboard(self) -> Path:
        return self.root / "storyboard"

    @property
    def shots(self) -> Path:
        return self.root / "shots"

    @property
    def renders(self) -> Path:
        return self.root / "renders"

    @property
    def edit(self) -> Path:
        return self.root / "edit"

    @property
    def deliver(self) -> Path:
        return self.root / "deliver"

    def shot(self, shot: str) -> Path:
        """Folder for one shot, e.g. shot("sh010") -> shots/sh010."""
        return self.shots / shot

    def shot_blend(self, shot: str) -> Path:
        return self.shot(shot) / f"{shot}.blend"

    def render_dir(self, shot: str, version: int, final: bool = False) -> Path:
        """Versioned frame folder, e.g. renders/previews/sh010/v003."""
        kind = "final" if final else "previews"
        return self.renders / kind / shot / f"v{version:03d}"


COMMON = Project(COMMON_NAME)


def project(name: str) -> Project:
    """Look up a project by folder name; raises if it doesn't exist."""
    p = Project(name)
    if not p.root.is_dir():
        raise FileNotFoundError(f"No project folder at {p.root}")
    return p


def list_projects() -> List[Project]:
    """All projects, excluding common and _-prefixed folders."""
    if not PROJECTS_DIR.is_dir():
        return []
    return [
        Project(d.name)
        for d in sorted(PROJECTS_DIR.iterdir())
        if d.is_dir() and d.name != COMMON_NAME and not d.name.startswith(("_", "."))
    ]
