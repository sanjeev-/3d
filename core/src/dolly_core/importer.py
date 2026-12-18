"""Import a legacy ``projects/<name>/`` folder into Dolly's layout, then (optionally) upload it as revision 1.

Steps:
1. Plan: map every file to its Dolly path (``LAYOUT_RULES``); skip junk.
2. Scan every .blend with Blender for external dependencies (libraries, images, sounds, ...).
3. Map dependencies that live outside the project: ``common/`` -> ``library/common/``, anything else ->
   ``library/external/<hash8>/<name>``. Missing and packed dependencies are recorded, never fatal.
4. Stage: copy files into the new layout; re-save each .blend with every dependency path rewritten relative to its
   new location.
5. Verify: open each staged .blend headlessly; every linked library must resolve and no dependency that existed
   before the import may be missing after it.
6. Commit (optional): upload blobs and write revision 1 with the import report in its metadata.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

BLENDER = os.environ.get("DOLLY_BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")
SCRIPTS = Path(__file__).parent / "blender"
SKIP_NAMES = {".DS_Store", ".gitignore", ".closed", "Thumbs.db"}
SKIP_SUFFIXES = {".blend1", ".blend2", ".dvc", ".pyc"}
SKIP_DIRS = {"__pycache__", ".dvc"}


def _blend_folder_rule(prefix: str, kind: str) -> Callable[[str], Optional[str]]:
    """assets/<kind-src>/<name>.blend -> <kind>/<name>/<name>.blend ; <name>_support/... -> <kind>/<name>/support/...
    anything else under the folder -> <kind>/_library/..."""
    def rule(rel: str) -> Optional[str]:
        if not rel.startswith(prefix):
            return None
        rest = rel[len(prefix):]
        head, _, tail = rest.partition("/")
        if not tail and head.endswith(".blend"):
            name = head[:-6]
            return f"{kind}/{name}/{head}"
        if head.endswith("_support"):
            return f"{kind}/{head[:-8]}/support/{tail}"
        return f"{kind}/_library/{rest}"
    return rule


def _prefix_rule(old: str, new: str) -> Callable[[str], Optional[str]]:
    return lambda rel: new + rel[len(old):] if rel.startswith(old) else None


LAYOUT_RULES: List[Callable[[str], Optional[str]]] = [
    _blend_folder_rule("assets/characters/", "characters"),
    _blend_folder_rule("assets/sets/", "settings"),
    _prefix_rule("assets/props/", "props/"),
    _prefix_rule("assets/", "assets/"),
    _prefix_rule("shots/", "scenes/"),
    _prefix_rule("script/", "screenplay/source/"),
]


def dolly_path(rel: str) -> str:
    for rule in LAYOUT_RULES:
        new = rule(rel)
        if new:
            return new
    return rel                                            # reference/, storyboard/, audio/, README.md, project.yaml…


def walk(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            p = Path(dirpath) / f
            if f in SKIP_NAMES or p.suffix in SKIP_SUFFIXES or f.startswith("._"):
                continue
            yield p


def run_blender(blend: Path, script: str, *args: str) -> None:
    r = subprocess.run([BLENDER, "-b", "--factory-startup", str(blend), "--python", str(SCRIPTS / script), "--", *args],
                       capture_output=True, text=True)
    if "DOLLY_" not in r.stdout:
        raise RuntimeError(f"Blender failed on {blend} ({script}):\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")


@dataclass
class ImportReport:
    project: str
    files: int = 0
    blends: int = 0
    bytes: int = 0
    skipped: List[str] = field(default_factory=list)
    external: List[dict] = field(default_factory=list)       # dependencies copied in from outside the project
    missing_before: List[dict] = field(default_factory=list) # already missing in the source; not our fault
    packed: int = 0
    verify: Dict[str, dict] = field(default_factory=dict)
    problems: List[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [f"{self.project}: {self.files} files ({self.bytes / 1e6:.1f} MB), {self.blends} .blend",
                 f"  external deps copied in: {len(self.external)}   packed: {self.packed}   "
                 f"already missing: {len(self.missing_before)}"]
        for m in self.missing_before[:10]:
            lines.append(f"    missing before import: {m['kind']} {m['name']!r} in {m['blend']} -> {m['raw'][:90]}")
        for e in self.external[:10]:
            lines.append(f"    external: {e['from'][-80:]} -> {e['to']}")
        lines += [f"  PROBLEM: {p}" for p in self.problems]
        lines.append("  verified OK" if not self.problems else "  NOT OK")
        return "\n".join(lines)


def stage(project_root: Path, common_root: Optional[Path], staging: Path, log=print) -> ImportReport:
    project_root, staging = project_root.resolve(), staging.resolve()
    common_root = common_root.resolve() if common_root else None
    rep = ImportReport(project_root.name)
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    # 1. plan
    plan: Dict[Path, Path] = {}                            # source abs -> staged abs
    for src in walk(project_root):
        plan[src] = staging / dolly_path(src.relative_to(project_root).as_posix())
    blends = [s for s in plan if s.suffix == ".blend"]
    rep.blends = len(blends)
    log(f"planned {len(plan)} files, {len(blends)} .blend")

    # 2. scan dependencies
    scans: Dict[Path, List[dict]] = {}
    with tempfile.TemporaryDirectory() as td:
        for b in blends:
            out = Path(td) / "scan.json"
            run_blender(b, "deps.py", "scan", str(out))
            scans[b] = json.loads(out.read_text())
            log(f"  scanned {b.relative_to(project_root)}: {len(scans[b])} deps")

    # 3. map dependencies
    mapping: Dict[str, str] = {str(s): str(d) for s, d in plan.items()}
    for b, recs in scans.items():
        for r in recs:
            src = Path(r["abs"])
            if r["packed"]:
                rep.packed += 1
                continue
            if not r["exists"]:
                rep.missing_before.append({**r, "blend": b.relative_to(project_root).as_posix()})
                continue
            if str(src) in mapping:
                continue
            if common_root and common_root in src.parents:
                dst = staging / "library/common" / src.relative_to(common_root)
            else:
                h = hashlib.sha256(str(src).encode()).hexdigest()[:8]
                dst = staging / "library/external" / h / src.name
            mapping[str(src)] = str(dst)
            plan[src] = dst
            rep.external.append({"from": str(src), "to": dst.relative_to(staging).as_posix(),
                                 "blend": b.relative_to(project_root).as_posix()})

    # 4. stage: copy files, re-save blends with rewritten paths
    for src, dst in plan.items():
        if src.suffix == ".blend" and src in scans:
            continue
        if src.is_dir():                                   # a directory dependency (e.g. image sequence folder)
            shutil.copytree(src, dst, dirs_exist_ok=True)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    with tempfile.TemporaryDirectory() as td:
        mp = Path(td) / "mapping.json"
        mp.write_text(json.dumps(mapping))
        for b in blends:
            out = Path(td) / "relink.json"
            run_blender(b, "deps.py", "relink", str(out), str(mp), str(plan[b]))
            log(f"  relinked {b.relative_to(project_root)} -> {plan[b].relative_to(staging)}")

    # 5. verify every staged blend
    pre_missing = {(m["blend"], m["kind"], m["name"]) for m in rep.missing_before}
    with tempfile.TemporaryDirectory() as td:
        for b in blends:
            out = Path(td) / "verify.json"
            staged = plan[b]
            run_blender(staged, "verify.py", str(out))
            v = json.loads(out.read_text())
            key = staged.relative_to(staging).as_posix()
            rep.verify[key] = v
            for lib in v["libraries"]:
                if not lib["exists"]:
                    rep.problems.append(f"{key}: library {lib['path']} does not resolve")
            src_rel = b.relative_to(project_root).as_posix()
            for m in v["missing_files"]:
                if (src_rel, m["kind"], m["name"]) not in pre_missing:
                    rep.problems.append(f"{key}: {m['kind']} {m['name']!r} -> {m['path']} missing after import")
            log(f"  verified {key}: {len(v['libraries'])} libraries, {len(v['missing_files'])} missing files")

    for p in staging.rglob("*"):
        if p.is_file():
            rep.files += 1
            rep.bytes += p.stat().st_size
    (staging / ".dolly-import.json").write_text(json.dumps(rep.__dict__, indent=1, default=str))
    return rep


def project_title(staging: Path, project: str) -> str:
    """Title from the legacy project.yaml if present, else the folder name."""
    y = staging / "project.yaml"
    if y.exists():
        for line in y.read_text().splitlines():
            if line.startswith("title:"):
                return line.split(":", 1)[1].strip().strip("'\"") or project
    return project.replace("_", " ").title()


def commit(store, project: str, staging: Path, rep: ImportReport, log=print):
    """Upload the staged tree and write revision 1."""
    if rep.problems:
        raise RuntimeError("refusing to commit an import with problems:\n" + "\n".join(rep.problems))
    files, uploaded = {}, 0
    for p in sorted(staging.rglob("*")):
        if not p.is_file() or p.name == ".dolly-import.json":
            continue
        h, up = store.put_file(p)
        files[p.relative_to(staging).as_posix()] = h
        uploaded += up
    report_hash = store.put_bytes((staging / ".dolly-import.json").read_bytes())
    rev = store.commit(project, files, f"Import from projects/{project}", author="dolly import",
                       expected_parent=None, meta={"import_report": report_hash})
    log(f"committed {project} revision {rev.revision}: {len(files)} files, {uploaded} new blobs uploaded")
    return rev
