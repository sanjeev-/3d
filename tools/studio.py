"""
Studio project management: create projects and move their large files
between this machine and S3 (via DVC).

    tools/studio new   poc_mystery_remake   # folder skeleton + S3 folder
    tools/studio open  poc_mystery_remake   # download large files to work on it
    tools/studio sync  poc_mystery_remake   # back up anytime: track + upload + verify
    tools/studio clear poc_mystery_remake   # free disk; refuses unless fully synced
    tools/studio close poc_mystery_remake   # sync + clear, for the end of a session
    tools/studio status

Large binaries (see DVC_OUTPUTS) live in s3://<BUCKET>/<project>/; everything
else (scripts, yaml, .scriv, the .dvc pointer files) lives in git.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Set

import click
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "marionette" / "src"))
from marionette.paths import COMMON, COMMON_NAME, PROJECTS_DIR, REPO_ROOT, Project, list_projects  # noqa: E402

BUCKET = "12thststudio-3d"

# Folders created by `new`. Git keeps the empty ones out of the repo, which is fine.
PROJECT_DIRS = [
    "script/exports",
    "reference/images",
    "reference/mocap",
    "storyboard/source",
    "storyboard/boards",
    "storyboard/animatic",
    "assets/characters",
    "assets/sets",
    "assets/props",
    "shots",
    "audio/dialogue",
    "audio/music",
    "audio/sfx",
    "renders/previews",
    "renders/final",
    "edit",
    "deliver",
]
COMMON_DIRS = [
    "assets/characters",
    "assets/sets",
    "assets/props",
    "assets/materials",
    "assets/hdris",
    "audio",
    "reference",
    "looks",
]

# Folders tracked whole by DVC (each gets one <folder>.dvc pointer).
# Everything not listed here goes to git.
DVC_OUTPUTS = [
    "assets",
    "reference",
    "storyboard/source",
    "storyboard/boards",
    "storyboard/animatic",
    "audio",
    "edit",
    "renders",
    "deliver",
]
COMMON_DVC_OUTPUTS = ["assets", "audio", "reference"]

# shots/ mixes .blend files (DVC) with .py scripts (git), so blends are tracked one by one.
SHOT_GLOBS = [
    "shots/**/*.blend",
    "shots/*/mocap",  # capture takes: video, CSV/JSON tracks, audio (tracked as one folder)
    "shots/**/*.mp4",
    "shots/**/*.mov",
    "shots/**/*.wav",
    "shots/**/*.caf",
    "shots/**/*.mp3",
]

# Files this big outside DVC would bloat git (GitHub rejects anything over 100 MB).
LARGE_FILE_BYTES = 5 * 1024 * 1024
IGNORED_NAMES = {".DS_Store"}
IGNORED_SUFFIXES = {".blend1", ".blend2", ".dvc"}


def remote_name(p: Project) -> str:
    return "common" if p.is_common else p.name


def dvc_outputs_for(p: Project) -> List[str]:
    return COMMON_DVC_OUTPUTS if p.is_common else DVC_OUTPUTS


def resolve(name: str) -> Project:
    p = COMMON if name == COMMON_NAME else Project(name)
    if not p.root.is_dir():
        raise click.ClickException(f"No project folder at {p.root}")
    return p


def run(*args: str, capture: bool = False) -> str:
    result = subprocess.run(args, cwd=REPO_ROOT, text=True, capture_output=capture)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip() if capture else ""
        raise click.ClickException(f"`{' '.join(args)}` failed. {detail}")
    return result.stdout if capture else ""


def dvc(*args: str, capture: bool = False) -> str:
    exe = Path(sys.executable).with_name("dvc")
    return run(str(exe) if exe.exists() else "dvc", *args, capture=capture)


def rel(path: Path) -> str:
    return str(path.relative_to(REPO_ROOT))


def pointer_files(p: Project) -> List[Path]:
    return sorted(p.root.rglob("*.dvc"))


def load_pointer(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def output_path(pointer: Path) -> Path:
    """The file or folder a .dvc pointer tracks (it sits next to it)."""
    return pointer.with_suffix("")


def has_content(path: Path) -> bool:
    return any(f.is_file() and f.name not in IGNORED_NAMES for f in path.rglob("*"))


def untracked_large_files(p: Project) -> List[Path]:
    """Big files that are covered by neither a DVC folder nor a per-file pointer."""
    covered = [p.root / o for o in dvc_outputs_for(p)]
    covered += [output_path(ptr) for ptr in pointer_files(p)]
    found = []
    for f in p.root.rglob("*"):
        if not f.is_file() or f.name in IGNORED_NAMES or f.suffix in IGNORED_SUFFIXES:
            continue
        if any(f == c or c in f.parents for c in covered):
            continue
        if f.stat().st_size >= LARGE_FILE_BYTES:
            found.append(f)
    return found


def ensure_remote(p: Project) -> None:
    name = remote_name(p)
    existing = dvc("remote", "list", capture=True).split()
    if name not in existing:
        folder = COMMON_NAME if p.is_common else p.name
        dvc("remote", "add", name, f"s3://{BUCKET}/{folder}")
        click.echo(f"Added DVC remote '{name}' -> s3://{BUCKET}/{folder}")


def tag_remote(pointer: Path, remote: str) -> None:
    """Pin every output in a .dvc file to the project's remote so pushes land in its S3 folder."""
    data = load_pointer(pointer)
    changed = False
    for out in data.get("outs", []):
        if out.get("remote") != remote:
            out["remote"] = remote
            changed = True
    if changed:
        pointer.write_text(yaml.safe_dump(data, sort_keys=False))
        run("git", "add", rel(pointer))


# --- cache bookkeeping, used by clear to free disk -------------------------

def cache_dir() -> Path:
    return Path(dvc("cache", "dir", capture=True).strip())


def cache_object(cache: Path, md5: str) -> Path:
    return cache / "files" / "md5" / md5[:2] / md5[2:]


def hashes_for(pointers: List[Path], cache: Path) -> Set[str]:
    """Every cache object a set of pointers refers to (folder manifests expanded)."""
    hashes: Set[str] = set()
    for ptr in pointers:
        for out in load_pointer(ptr).get("outs", []):
            md5 = out.get("md5")
            if not md5:
                continue
            if md5.endswith(".dir"):
                manifest = cache_object(cache, md5)
                if manifest.exists():
                    hashes.update(entry["md5"] for entry in json.loads(manifest.read_text()))
                # The manifest itself is tiny; keep it so later runs can still expand it.
            else:
                hashes.add(md5)
    return hashes


def remote_urls() -> Dict[str, str]:
    lines = dvc("remote", "list", capture=True).splitlines()
    return dict(line.split(None, 1) for line in lines if line.strip())


def missing_in_s3(pointers: List[Path], cache: Path) -> Dict[Path, Set[str]]:
    """
    For each pointer, the hashes it needs that are absent from its S3 folder.

    Lists the bucket directly: `dvc status --cloud` reports "in sync" even
    when objects have been deleted from the remote, so it can't be trusted
    before deleting local copies.
    """
    import s3fs  # installed with dvc[s3]

    urls = remote_urls()
    fs = s3fs.S3FileSystem()
    listed: Dict[str, Set[str]] = {}
    missing: Dict[Path, Set[str]] = {}
    for ptr in pointers:
        for out in load_pointer(ptr).get("outs", []):
            remote = out.get("remote")
            if not remote:
                raise click.ClickException(f"{rel(ptr)} has no remote; run `sync` to tag it.")
            if remote not in listed:
                base = remote_base(urls[remote])
                fs.invalidate_cache()
                keys = fs.find(base) if fs.exists(base) else []
                # <base>ab/cdef... -> abcdef...
                listed[remote] = {key[len(base):].replace("/", "", 1) for key in keys}
            wanted = {out["md5"]} | hashes_for([ptr], cache)
            gone = wanted - listed[remote]
            if gone:
                missing.setdefault(ptr, set()).update(gone)
    return missing


def remote_base(url: str) -> str:
    return url.removeprefix("s3://").rstrip("/") + "/files/md5/"


def drop_remote_manifests(pointers: List[Path]) -> None:
    """
    Delete folder manifests (.dir) from S3 so the next push re-checks every file.

    When a folder's manifest is already on the remote, `dvc push` assumes all
    of the folder's files are too and uploads nothing.
    """
    import s3fs

    urls = remote_urls()
    fs = s3fs.S3FileSystem()
    for ptr in pointers:
        for out in load_pointer(ptr).get("outs", []):
            md5 = out.get("md5", "")
            if md5.endswith(".dir"):
                key = remote_base(urls[out["remote"]]) + f"{md5[:2]}/{md5[2:]}"
                if fs.exists(key):
                    fs.rm(key)


# --- commands --------------------------------------------------------------

@click.group()
def cli() -> None:
    """Manage studio projects and their S3-backed large files."""


@cli.command()
@click.argument("name")
def new(name: str) -> None:
    """Create a project folder skeleton and its S3 remote."""
    p = COMMON if name == COMMON_NAME else Project(name)
    if p.root.exists():
        raise click.ClickException(f"{p.root} already exists")
    for d in COMMON_DIRS if p.is_common else PROJECT_DIRS:
        (p.root / d).mkdir(parents=True, exist_ok=True)
    if not p.is_common:
        (p.root / "project.yaml").write_text(
            yaml.safe_dump(
                {
                    "title": name.replace("_", " ").title(),
                    "fps": 24,
                    "resolution": [1920, 1080],
                    "render_engine": "BLENDER_EEVEE",
                    "look": None,
                    "common_assets": [],
                },
                sort_keys=False,
            )
        )
        (p.root / "README.md").write_text(f"# {name}\n\nLogline:\n\nStatus:\n")
    ensure_remote(p)
    click.echo(f"Created {rel(p.root)}")


def closed_marker(p: Project) -> Path:
    """Local-only flag (git-ignored) saying the project's large files were cleared."""
    return p.root / ".closed"


def require_open(p: Project) -> None:
    # A cleared project has pointers but no files; tracking now would record
    # the empty (or half-recreated) folders as the new version.
    if closed_marker(p).exists():
        raise click.ClickException(f"{p.name} is closed. Run `open {p.name}` first.")


def track(p: Project) -> None:
    """dvc-add the project's large-file folders and shot .blends, tagged with its remote."""
    ensure_remote(p)
    targets = [rel(p.root / o) for o in dvc_outputs_for(p) if (p.root / o).is_dir() and has_content(p.root / o)]
    if not p.is_common:
        for pattern in SHOT_GLOBS:
            targets += [rel(f) for f in sorted(p.root.glob(pattern))]
        # a file inside a tracked folder (e.g. audio under shots/x/mocap) is covered by that folder
        folders = [Path(t) for t in targets if Path(t).is_dir()]
        targets = [t for t in dict.fromkeys(targets) if not any(d in Path(t).parents for d in folders)]
    if targets:
        dvc("add", "--quiet", *targets)
        for ptr in pointer_files(p):
            tag_remote(ptr, remote_name(p))


def warn_loose_files(p: Project) -> None:
    for f in untracked_large_files(p):
        click.echo(f"  warning: {rel(f)} is large and outside DVC folders; it stays local only.")


def remind_git(p: Project) -> None:
    dirty = run("git", "status", "--porcelain", "--", rel(p.root), capture=True).strip()
    if dirty:
        click.echo("Commit and push so GitHub has the matching .dvc pointers:\n" + dirty)


def do_sync(p: Project) -> None:
    require_open(p)
    track(p)
    pointers = [ptr for ptr in pointer_files(p) if output_path(ptr).exists()]
    if not pointers:
        click.echo("Nothing to sync yet.")
        return
    dvc("push", *[rel(ptr) for ptr in pointers])
    cache = cache_dir()
    missing = missing_in_s3(pointers, cache)
    if missing:
        click.echo(f"{sum(map(len, missing.values()))} file(s) missing from S3 despite the push; re-uploading.")
        drop_remote_manifests(list(missing))
        dvc("push", *[rel(ptr) for ptr in missing])
        missing = missing_in_s3(pointers, cache)
    if missing:
        lines = [f"{rel(ptr)}: {h}" for ptr, hs in missing.items() for h in sorted(hs)]
        raise click.ClickException("Still missing from S3:\n  " + "\n  ".join(lines[:20]))
    size = sum(o.get("size", 0) for ptr in pointers for o in load_pointer(ptr).get("outs", []))
    click.echo(f"Synced {p.name}: {size / 1e9:.2f} GB verified in S3.")
    warn_loose_files(p)


def do_clear(p: Project) -> None:
    pointers = pointer_files(p)
    present = [ptr for ptr in pointers if output_path(ptr).exists()]
    if not present:
        closed_marker(p).touch()
        click.echo(f"{p.name} is already clear.")
        return

    # Refuse unless the local files are exactly what's recorded and uploaded.
    targets = [rel(ptr) for ptr in present]
    changed = json.loads(dvc("status", "--json", *targets, capture=True) or "{}")
    if changed:
        raise click.ClickException(
            "Changes not synced yet; run `sync` (or `close`) first:\n  " + "\n  ".join(changed)
        )
    cache = cache_dir()
    missing = missing_in_s3(present, cache)
    if missing:
        raise click.ClickException(
            f"{sum(map(len, missing.values()))} file(s) aren't in S3; run `sync` first. Nothing deleted."
        )

    # Delete workspace copies, then cache objects no other project still needs.
    mine = hashes_for(present, cache)
    others = [ptr for ptr in PROJECTS_DIR.rglob("*.dvc") if ptr not in pointers]
    keep = hashes_for(others, cache)
    size = sum(o.get("size", 0) for ptr in present for o in load_pointer(ptr).get("outs", []))
    for ptr in present:
        out = output_path(ptr)
        shutil.rmtree(out) if out.is_dir() else out.unlink()
    for md5 in mine - keep:
        obj = cache_object(cache, md5)
        if obj.exists():
            obj.unlink()
    closed_marker(p).touch()
    click.echo(f"Cleared {p.name}: {size / 1e9:.2f} GB removed locally (safe in S3).")
    warn_loose_files(p)


@cli.command()
@click.argument("name")
def sync(name: str) -> None:
    """Back up: record changes, upload to S3, verify. Deletes nothing."""
    p = resolve(name)
    do_sync(p)
    remind_git(p)


@cli.command()
@click.argument("name")
def clear(name: str) -> None:
    """Free disk by deleting local large files. Refuses unless everything is in S3."""
    p = resolve(name)
    do_clear(p)
    remind_git(p)


@cli.command()
@click.argument("name")
def close(name: str) -> None:
    """End of session: sync, then clear."""
    p = resolve(name)
    do_sync(p)
    do_clear(p)
    remind_git(p)


@cli.command(name="open")
@click.argument("name")
def open_(name: str) -> None:
    """Download a project's large files from S3 to work on it."""
    p = resolve(name)
    pointers = pointer_files(p)
    if pointers:
        dvc("pull", *[rel(ptr) for ptr in pointers])
    closed_marker(p).unlink(missing_ok=True)
    click.echo(f"{p.name} is open.")


@cli.command()
def status() -> None:
    """Show which projects are open (local) or closed (in S3 only)."""
    projects = [COMMON] + list_projects() if COMMON.root.is_dir() else list_projects()
    for p in projects:
        pointers = pointer_files(p)
        size = sum(o.get("size", 0) for ptr in pointers for o in load_pointer(ptr).get("outs", []))
        local = sum(output_path(ptr).exists() for ptr in pointers)
        if closed_marker(p).exists():
            state = "closed (in S3)"
        elif not pointers:
            state = "open, nothing synced"
        elif local == len(pointers):
            state = "open"
        else:
            state = f"partial ({local}/{len(pointers)} local)"
        click.echo(f"{p.name:<28} {state:<22} {size / 1e9:6.2f} GB tracked")


if __name__ == "__main__":
    cli()
