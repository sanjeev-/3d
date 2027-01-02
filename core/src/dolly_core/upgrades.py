"""Upgrades: improvements Dolly's code can bring to a base model or a character file, proposed as a new version.

Overnight and daytime work mostly lands as code. An upgrade is how that code reaches the files: Dolly's refresh
(backend ``production.latest.refresh``, run after each deploy of the workers) proposes every upgrade a file doesn't
have yet as a change with its review, the Latest version next to the Approved one. Nothing is ever applied: the
filmmaker approves.

An upgrade's version is a hash of the source files that make it, so any change to that code is a new version, and
the refresh proposes it again (once per version and file: a rejected version isn't proposed again).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

PKG = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Upgrade:
    id: str
    job_type: str             # the job that builds it and proposes the change
    title: str                # plain words for the version's summary ("Turn and talk motion tests ...")
    sources: tuple[str, ...]  # files under dolly_core whose code makes it

    @property
    def version(self) -> str:
        h = hashlib.sha256()
        for s in self.sources:
            h.update(s.encode() + b"\0" + (PKG / s).read_bytes() + b"\0")
        return h.hexdigest()[:12]


UPGRADES: tuple[Upgrade, ...] = (
    Upgrade("motion_tests", "character.motion_tests",
            "Turn and talk motion tests next to the walk, with eyes that blink and move",
            ("motiontests.py", "eyes.py", "retarget.py", "performance.py", "blender/motion_tests.py")),
    Upgrade("contact_ease", "character.contact_ease",
            "The walk's feet eased into each contact: the knees don't pop at the heel strike, the forefoot doesn't slap down",
            ("contactease.py", "blender/contact_ease.py")),
)


def by_id(upgrade_id: str) -> Upgrade:
    for u in UPGRADES:
        if u.id == upgrade_id:
            return u
    raise KeyError(upgrade_id)
