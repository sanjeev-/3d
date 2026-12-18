"""``dolly`` command line (local/dev use)."""
from __future__ import annotations

import os
from pathlib import Path

import click

from . import importer

REPO = Path(__file__).resolve().parents[3]


def make_store():
    import boto3
    from .storage import Store
    # Never act with whatever keys happen to be in the environment (they may be account root): use the dolly profile.
    session = boto3.Session(profile_name=os.environ.get("DOLLY_AWS_PROFILE", "dolly-dev"))
    return Store(session.client("s3"), os.environ.get("DOLLY_BUCKET", "12thststudio-3d"),
                 os.environ.get("DOLLY_PREFIX", "dolly-dev/"))


@click.group()
def main():
    """Dolly."""


@main.command("import")
@click.argument("project")
@click.option("--projects-dir", type=click.Path(path_type=Path), default=REPO / "projects")
@click.option("--staging", type=click.Path(path_type=Path), default=None, help="default: scratch/dolly_import/<project>")
@click.option("--commit/--dry-run", default=False, help="upload and write revision 1 (default: stage + verify only)")
def import_(project, projects_dir, staging, commit):
    """Import projects/PROJECT into Dolly's layout; verify; optionally upload as revision 1."""
    src = projects_dir / project
    if not src.is_dir():
        raise click.ClickException(f"no such project: {src}")
    staging = staging or REPO / "scratch/dolly_import" / project
    rep = importer.stage(src, projects_dir / "common", staging, log=click.echo)
    click.echo(rep.summary())
    if commit:
        importer.commit(make_store(), project, staging, rep, log=click.echo)
    elif not rep.problems:
        click.echo(f"staged at {staging}; re-run with --commit to upload")
