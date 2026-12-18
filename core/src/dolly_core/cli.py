"""``dolly`` command line (local/dev use)."""
from __future__ import annotations

import os
from pathlib import Path

import click

from . import importer

REPO = Path(__file__).resolve().parents[3]


def make_store():
    from .config import store_from_env
    return store_from_env()


@click.group()
def main():
    """Dolly."""


@main.command("import")
@click.argument("project")
@click.option("--projects-dir", type=click.Path(path_type=Path), default=REPO / "projects")
@click.option("--staging", type=click.Path(path_type=Path), default=None, help="default: scratch/dolly_import/<project>")
@click.option("--commit/--dry-run", default=False, help="upload and write revision 1 (default: stage + verify only)")
@click.option("--org", default="personal", show_default=True, help="org slug that owns the project")
def import_(project, projects_dir, staging, commit, org):
    """Import projects/PROJECT into Dolly's layout; verify; optionally upload as revision 1."""
    src = projects_dir / project
    if not src.is_dir():
        raise click.ClickException(f"no such project: {src}")
    staging = staging or REPO / "scratch/dolly_import" / project
    rep = importer.stage(src, projects_dir / "common", staging, log=click.echo)
    click.echo(rep.summary())
    if commit:
        store = make_store()
        importer.commit(store, project, staging, rep, log=click.echo)
        store.write_info(project, {"org": org, "title": importer.project_title(staging, project)})
    elif not rep.problems:
        click.echo(f"staged at {staging}; re-run with --commit to upload")


@main.command("set-info")
@click.argument("project")
@click.option("--org", required=True)
@click.option("--title", default=None)
def set_info(project, org, title):
    """Record a project's owning org (and title) in S3."""
    store = make_store()
    info = store.read_info(project)
    info.update({"org": org, **({"title": title} if title else {})})
    store.write_info(project, info)
    click.echo(f"{project}: {info}")
