"""``dolly`` command line (local/dev use). Recording projects and revisions needs the database, so that part lives in
the backend: ``manage.py import_project``."""
from __future__ import annotations

from pathlib import Path

import click

from . import importer

REPO = Path(__file__).resolve().parents[3]


@click.group()
def main():
    """Dolly."""


@main.command("stage")
@click.argument("project")
@click.option("--projects-dir", type=click.Path(path_type=Path), default=REPO / "projects")
@click.option("--staging", type=click.Path(path_type=Path), default=None, help="default: scratch/dolly_import/<project>")
def stage(project, projects_dir, staging):
    """Stage projects/PROJECT in Dolly's layout and verify it (nothing is uploaded)."""
    src = projects_dir / project
    if not src.is_dir():
        raise click.ClickException(f"no such project: {src}")
    rep = importer.stage(src, projects_dir / "common", staging or REPO / "scratch/dolly_import" / project, log=click.echo)
    click.echo(rep.summary())
