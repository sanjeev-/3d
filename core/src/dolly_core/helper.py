"""The Dolly helper: runs on your Mac so Dolly can open files in desktop Blender and save them back (DOLLY.md 7.7).

    tools/dolly-helper            # or started by tools/dolly-dev

It listens on 127.0.0.1 only. The browser (Dolly's page, from an allowed origin) can ask it to pair and to open a file;
the Blender add-on saves through it with a key that only this Mac has (in ~/.config/dolly/helper.json). Files go
straight between the Mac and S3 through signed URLs from Dolly, so the Mac holds no AWS keys.

Working copies live in ~/Dolly/<project>/<project path>, with linked sets and characters at the same relative paths
as in the project, so links resolve. ~/Dolly/<project>/.dolly/state.json remembers which version of each file you
opened (the base a save is checked against) and the hash of every downloaded file (so unchanged files aren't fetched
again).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("DOLLY_HELPER_PORT", "7788"))
CONFIG = Path(os.environ.get("DOLLY_HELPER_CONFIG", Path.home() / ".config" / "dolly" / "helper.json"))
WORKDIR = Path(os.environ.get("DOLLY_WORKDIR", Path.home() / "Dolly"))
# your Scrivener scripts: one place on this Mac (the repo's writing/ folder, kept out of git), any subfolders
WRITING = Path(os.environ.get("DOLLY_WRITING", Path(__file__).resolve().parents[3] / "writing"))
BLENDER = os.environ.get("DOLLY_BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")
ADDON = Path(__file__).parent / "blender" / "dolly_addon.py"
ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173", *filter(None, os.environ.get("DOLLY_APP_ORIGINS", "").split(","))}
VERSION = "2"
_lock = threading.Lock()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_config() -> dict:
    cfg = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    if "local_key" not in cfg:                               # the add-on's key: only readable on this Mac
        cfg["local_key"] = secrets.token_hex(24)
        save_config(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, indent=1))
    os.chmod(CONFIG, 0o600)


class DollyAPI:
    def __init__(self, api: str, token: str):
        self.api, self.token = api.rstrip("/") + "/", token

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(self.api + path.lstrip("/"), method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Token {self.token}", "Content-Type": "application/json",
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {"detail": f"HTTP {e.code}"}


def project_dir(project: str) -> Path:
    return WORKDIR / project


def state_of(project: str) -> dict:
    p = project_dir(project) / ".dolly" / "state.json"
    return json.loads(p.read_text()) if p.exists() else {"bases": {}, "hashes": {}}


def save_state(project: str, st: dict) -> None:
    p = project_dir(project) / ".dolly" / "state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, indent=1))


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".dl-")
    with os.fdopen(fd, "wb") as out, urllib.request.urlopen(url, timeout=600) as r:
        shutil.copyfileobj(r, out, 1 << 20)
    os.replace(tmp, dest)


def checkout(api: DollyAPI, project: str, path: str) -> dict:
    """Fetch the file and everything it links. A local copy you changed but haven't saved to Dolly is never
    overwritten: if Dolly has a newer version too, yours is kept next to it as <name>.mine-<time>.blend."""
    code, m = api.call("GET", f"projects/{project}/checkout/?path={urllib.request.quote(path)}")
    if code != 200:
        raise RuntimeError(m.get("detail", f"checkout failed ({code})"))
    root = project_dir(project)
    st = state_of(project)
    fetched, kept, mine = 0, None, False
    target = root / path
    base = st["bases"].get(path)
    if target.exists() and base and sha256(target) != base:  # you edited it here since you opened or saved it
        if m["base"] == base:
            mine = True                                      # Dolly hasn't moved: carry on with your copy
        else:
            kept = target.with_name(f"{target.stem}.mine-{time.strftime('%Y%m%d-%H%M%S')}.blend")
            shutil.move(target, kept)                        # Dolly has a newer version: set yours aside
    for rel, h in m["files"].items():
        if rel == path and mine:
            continue
        dest = root / rel
        if dest.exists() and st["hashes"].get(rel) == h:
            continue
        download(m["urls"][h], dest)
        st["hashes"][rel] = h
        fetched += 1
    if not mine:
        st["bases"][path] = m["base"]
    save_state(project, st)
    return {"file": str(target), "downloaded": fetched, "kept": str(kept) if kept else None, "your_copy": mine,
            "revision": m["revision"], "title": m["title"]}


def open_in_blender(file: str) -> None:
    env = dict(os.environ, DOLLY_HELPER_URL=f"http://127.0.0.1:{PORT}")
    subprocess.Popen([BLENDER, file, "--python", str(ADDON)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def where(file: str) -> tuple[str, str]:
    """(project, project path) for a working copy under WORKDIR."""
    rel = Path(file).resolve().relative_to(WORKDIR.resolve())
    return rel.parts[0], "/".join(rel.parts[1:])


def save_back(api: DollyAPI, file: str, message: str = "") -> dict:
    project, path = where(file)
    st = state_of(project)
    base = st["bases"].get(path)
    if not base:
        raise RuntimeError("Dolly didn't open this file, so it doesn't know which version it came from. Open it from Dolly.")
    f = Path(file)
    h = sha256(f)
    code, up = api.call("POST", f"projects/{project}/uploads/", {"sha256": h})
    if code != 200:
        raise RuntimeError(up.get("detail", f"upload refused ({code})"))
    if not up.get("exists"):
        with open(f, "rb") as data:
            req = urllib.request.Request(up["url"], data=data, method="PUT", headers={
                "Content-Length": str(f.stat().st_size), "Content-Type": "application/octet-stream"})   # as signed
            with urllib.request.urlopen(req, timeout=1800):
                pass
    code, r = api.call("POST", f"projects/{project}/save/", {"path": path, "sha256": h, "base": base, "message": message})
    if code == 409:
        return {"conflict": True, "detail": r.get("detail")}
    if code != 200:
        raise RuntimeError(r.get("detail", f"save failed ({code})"))
    st["bases"][path], st["hashes"][path] = h, h
    save_state(project, st)
    return {"revision": r.get("revision"), "unchanged": r.get("unchanged", False), "project": project, "path": path}


def export_scene(api: DollyAPI, project: str, scene_id: str, reveal: bool = True) -> dict:
    """Download a scene's shot renders (ProRes .mov) and write timeline files for DaVinci Resolve next to them:
    ~/Dolly/<project>/exports/scene_NN/{<shot>.mov, Scene NN.fcpxml, Scene NN.edl}."""
    from . import resolve
    code, m = api.call("GET", f"projects/{project}/script-scenes/{scene_id}/export/")
    if code != 200:
        raise RuntimeError(m.get("detail", f"export failed ({code})"))
    if not m["shots"]:
        raise RuntimeError("None of this scene's shots has a render yet. Render the scene first.")
    n = m["scene"]["order"] + 1
    folder = project_dir(project) / "exports" / f"scene_{n:02d}"
    folder.mkdir(parents=True, exist_ok=True)
    st = state_of(project)
    have = st.setdefault("exports", {})
    clips, fetched = [], 0
    for sh in m["shots"]:
        dest = folder / f"{sh['slug']}.mov"
        if not (dest.exists() and have.get(str(dest)) == sh["mov"]):
            download(sh["url"], dest)
            have[str(dest)] = sh["mov"]
            fetched += 1
        clips.append({"name": f"{sh['order'] + 1}. {sh['title'] or sh['slug']}", "path": str(dest), "frames": sh["frames"],
                      "has_audio": sh["has_audio"]})
    save_state(project, st)
    first = m["shots"][0]
    name = f"Scene {n:02d} - {m['scene']['heading']}"
    safe = "".join(ch if ch.isalnum() or ch in " -_." else "_" for ch in name)[:120]
    fx, ed = folder / f"{safe}.fcpxml", folder / f"{safe}.edl"
    fx.write_text(resolve.fcpxml(name, m["fps"], first.get("width") or 1920, first.get("height") or 1080, clips))
    ed.write_text(resolve.edl(name, m["fps"], clips))
    if reveal and sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    return {"folder": str(folder), "fcpxml": str(fx), "edl": str(ed), "shots": len(clips), "downloaded": fetched,
            "missing": m["missing"], "stale": [s["slug"] for s in m["shots"] if s["stale"]],
            "previews": [s["slug"] for s in m["shots"] if s["quality"] != "final"]}


# ---------- Scrivener: the script's .scriv, edited in Scrivener on this Mac and synced back to Dolly ----------
SCRIV_LOCAL_ONLY = {"user.lock", ".DS_Store"}       # Scrivener's open-file lock and Finder litter: never synced


def scriv_manifest(folder: Path) -> dict:
    """{path inside the .scriv: sha256} of the package as it is on disk."""
    if not folder.is_dir():
        return {}
    return {f.relative_to(folder).as_posix(): sha256(f) for f in sorted(folder.rglob("*"))
            if f.is_file() and f.name not in SCRIV_LOCAL_ONLY}


def package_hash(files: dict) -> str:
    """Same as Dolly's screenplay.services.package_hash."""
    body = "\n".join(f"{p}={h}" for p, h in sorted(files.items()) if Path(p).name not in SCRIV_LOCAL_ONLY)
    return hashlib.sha256(body.encode()).hexdigest()


def _changes(old: dict, new: dict) -> dict:
    return {"changed": sorted(p for p in new if p in old and old[p] != new[p]), "added": sorted(p for p in new if p not in old),
            "removed": sorted(p for p in old if p not in new)}


_SCRIV_ID = re.compile(r'<ScrivenerProject\b[^>]*\bIdentifier="([0-9A-Fa-f-]{36})"')


def script_id(folder: Path) -> str | None:
    """A Scrivener project's own ID (the Identifier in its .scrivx). It stays the same when you rename or move it."""
    for x in folder.glob("*.scrivx"):                   # Scrivener renames the .scrivx with the package: never by name
        try:
            with open(x, "rb") as f:
                m = _SCRIV_ID.search(f.read(4096).decode("utf-8", "replace"))
        except OSError:
            continue
        if m:
            return m.group(1).upper()
    return None


def list_scripts(root: Path | None = None) -> list[dict]:
    """Every Scrivener project under writing/ (any depth), newest first. Set-aside copies (.mine-) aren't listed."""
    root = root or WRITING
    out, stack = [], [root] if root.is_dir() else []
    while stack:
        d = stack.pop()
        for c in sorted(d.iterdir()):
            if not c.is_dir() or c.name.startswith("."):
                continue
            if c.suffix == ".scriv":                     # a package: don't look inside it
                if ".mine-" not in c.name and (sid := script_id(c)):
                    out.append({"id": sid, "name": c.name[:-len(".scriv")], "folder": c.relative_to(root).as_posix(),
                                "modified": max((f.stat().st_mtime for f in c.rglob("*") if f.is_file()), default=0),
                                "open_in_scrivener": (c / "Files" / "user.lock").exists() or (c / "user.lock").exists()})
            else:
                stack.append(c)
    return sorted(out, key=lambda s: -s["modified"])


def find_script(sid: str, root: Path | None = None) -> Path:
    """The linked script's folder in writing/, wherever it is now. Raises if it's missing or there are two copies."""
    root = root or WRITING
    hits = [s for s in list_scripts(root) if s["id"] == sid.upper()]
    if not hits:
        raise RuntimeError(f"The linked script isn't in {root} any more. Put it back, or link another on the project's "
                           "settings page.")
    if len(hits) > 1:
        raise RuntimeError("Two copies of the linked script are in writing/ (" + ", ".join(h["folder"] for h in hits)
                           + "), for example a Finder duplicate. Move one out, so Dolly knows which you're writing in.")
    return root / hits[0]["folder"]


def _scriv_folder(project: str, path: str, script: str | None) -> Path:
    """The .scriv this Mac edits: the linked script in writing/, or (not linked) Dolly's copy in ~/Dolly/<project>/."""
    return find_script(script) if script else project_dir(project) / path


def checkout_scriv(api: DollyAPI, project: str, path: str, script: str | None = None) -> dict:
    """Bring Dolly's version of the project's .scriv to this Mac: the linked script in writing/ (``script``: its ID),
    else ~/Dolly/<project>/<path>. Edits you haven't synced are never lost: if Dolly hasn't changed, your copy is kept
    as it is; if both changed, yours is moved aside as <name>.mine-<time>.scriv (out of writing/, into
    ~/Dolly/<project>/set-aside/, so writing/ never holds two copies). The first time a script is linked, the copy
    in writing/ is the one you're writing: it's never replaced, and syncing it sends it to Dolly."""
    folder = _scriv_folder(project, path, script)
    code, m = api.call("GET", f"projects/{project}/checkout/?path={urllib.request.quote(path)}")
    st = state_of(project)
    known = st.setdefault("packages", {}).get(path)
    if script and (code == 404 or not known or known.get("script") != script):
        # newly linked (or linked to another script): what's in writing/ is yours; Dolly's version, if any, is the base
        base = m if code == 200 else {"base": package_hash({}), "files": {}}
        if code not in (200, 404):
            raise RuntimeError(m.get("detail", f"checkout failed ({code})"))
        st["packages"][path] = {"base": base["base"], "files": base["files"], "script": script}
        save_state(project, st)
        return {"folder": str(folder), "your_copy": True, "kept": None, "downloaded": 0, "linked": True,
                **_changes(base["files"], scriv_manifest(folder))}
    if code != 200:
        raise RuntimeError(m.get("detail", f"checkout failed ({code})"))
    local = scriv_manifest(folder)
    edited = bool(known) and local != known["files"]
    if folder.exists() and not known and local and local != m["files"]:
        edited = True                                        # a folder Dolly didn't put there: treat it as yours
    if edited and known and known["base"] == m["base"]:
        return {"folder": str(folder), "your_copy": True, "kept": None, "downloaded": 0, **_changes(known["files"], local)}
    kept = None
    if edited:
        name = f"{folder.name[:-len('.scriv')]}.mine-{time.strftime('%Y%m%d-%H%M%S')}.scriv"
        kept = project_dir(project) / "set-aside" / name if script else folder.with_name(name)
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(folder, kept)
        local = {}
    fetched = 0
    for rel, h in m["files"].items():
        if local.get(rel) != h:
            download(m["urls"][h], folder / rel)
            fetched += 1
    for rel in set(local) - set(m["files"]):                  # files Dolly's version doesn't have
        (folder / rel).unlink(missing_ok=True)
    st["packages"][path] = {"base": m["base"], "files": m["files"], **({"script": script} if script else {})}
    save_state(project, st)
    return {"folder": str(folder), "your_copy": False, "kept": str(kept) if kept else None, "downloaded": fetched}


def scriv_status(api: DollyAPI, project: str, path: str, script: str | None = None) -> dict:
    folder = _scriv_folder(project, path, script)
    known = state_of(project).get("packages", {}).get(path)
    if not known or not folder.is_dir() or (script and known.get("script") != script):
        return {"opened": False, "folder": str(folder), "name": folder.name[:-len(".scriv")]}
    ch = _changes(known["files"], scriv_manifest(folder))
    code, r = api.call("GET", f"projects/{project}/package-state/?path={urllib.request.quote(path)}")
    return {"opened": True, "folder": str(folder), "name": folder.name[:-len(".scriv")], "edited": any(ch.values()), **ch,
            "dolly_newer": code == 200 and r["base"] != known["base"], "open_in_scrivener": (folder / "user.lock").exists() or (folder / "Files" / "user.lock").exists()}


def sync_scriv(api: DollyAPI, project: str, path: str, message: str = "", script: str | None = None) -> dict:
    """Your .scriv -> Dolly: upload what changed, then Dolly saves it as a revision and re-imports the script.
    A snapshot is taken first, so a save Scrivener makes meanwhile can't send a half-written file."""
    folder = _scriv_folder(project, path, script)
    st = state_of(project)
    known = st.get("packages", {}).get(path)
    if not known or (script and known.get("script") != script):
        raise RuntimeError("Open the script in Scrivener from Dolly first, so Dolly knows which version you started from.")
    with tempfile.TemporaryDirectory() as td:
        snap = Path(td) / folder.name
        shutil.copytree(folder, snap, ignore=shutil.ignore_patterns(*SCRIV_LOCAL_ONLY))
        files = scriv_manifest(snap)
        have = set(known["files"].values())
        for rel, h in files.items():
            if h in have:
                continue
            code, up = api.call("POST", f"projects/{project}/uploads/", {"sha256": h})
            if code != 200:
                raise RuntimeError(up.get("detail", f"upload refused ({code})"))
            if not up.get("exists"):
                f = snap / rel
                with open(f, "rb") as data:
                    req = urllib.request.Request(up["url"], data=data, method="PUT", headers={
                        "Content-Length": str(f.stat().st_size), "Content-Type": "application/octet-stream"})
                    with urllib.request.urlopen(req, timeout=600):
                        pass
            have.add(h)
    code, r = api.call("POST", f"projects/{project}/save-package/", {"path": path, "base": known["base"], "files": files,
                                                                    "message": message})
    if code == 409:
        return {"conflict": True, "detail": r.get("detail")}
    if code != 200:
        raise RuntimeError(r.get("detail", f"sync failed ({code})"))
    st["packages"][path] = {"base": r["base"], "files": files, **({"script": script} if script else {})}
    save_state(project, st)
    return r


def open_in_scrivener(folder: str) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", folder])                  # a .scriv package opens in Scrivener


class Handler(BaseHTTPRequestHandler):
    server_version = "DollyHelper/" + VERSION

    def log_message(self, fmt, *args):                      # quiet
        pass

    def _origin_ok(self) -> bool:
        return self.headers.get("Origin") in ORIGINS

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        o = self.headers.get("Origin")
        if o in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):                                   # CORS preflight from Dolly's page
        self.send_response(204 if self._origin_ok() else 403)
        if self._origin_ok():
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _api(self) -> DollyAPI | None:
        cfg = load_config()
        return DollyAPI(cfg["api"], cfg["token"]) if cfg.get("token") else None

    def do_GET(self):
        if self.path.startswith("/status"):
            cfg = load_config()
            return self._send(200, {"ok": True, "version": VERSION, "paired": bool(cfg.get("token")), "user": cfg.get("user"),
                                    "api": cfg.get("api"), "workdir": str(WORKDIR), "blender": Path(BLENDER).exists()})
        if self.path.startswith("/scriv/status"):           # Dolly's Script page polls this
            if not self._origin_ok():
                return self._send(403, {"detail": "from Dolly's page"})
            api = self._api()
            if api is None:
                return self._send(409, {"detail": "not paired"})
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            try:
                return self._send(200, scriv_status(api, q.get("project", [""])[0], q.get("path", [""])[0],
                                                    q.get("script", [""])[0] or None))
            except Exception as err:                        # noqa: BLE001
                return self._send(500, {"detail": str(err)})
        if self.path.startswith("/scripts"):                # the project settings page: scripts you can link
            if not self._origin_ok():
                return self._send(403, {"detail": "from Dolly's page"})
            return self._send(200, {"writing": str(WRITING), "exists": WRITING.is_dir(), "scripts": list_scripts()})
        if self.path.startswith("/state"):                  # for the add-on's panel
            if self.headers.get("X-Dolly-Key") != load_config()["local_key"]:
                return self._send(403, {"detail": "bad key"})
            from urllib.parse import parse_qs, urlparse
            file = parse_qs(urlparse(self.path).query).get("file", [""])[0]
            try:
                project, path = where(file)
            except ValueError:
                return self._send(200, {"dolly": False})
            st = state_of(project)
            base = st["bases"].get(path)
            return self._send(200, {"dolly": bool(base), "project": project, "path": path,
                                    "changed": bool(base) and Path(file).exists() and sha256(Path(file)) != base})
        self._send(404, {"detail": "not found"})

    def do_POST(self):
        try:
            if self.path == "/pair":
                if not self._origin_ok():
                    return self._send(403, {"detail": "pair from Dolly's page"})
                b = self._body()
                cfg = load_config()
                cfg.update(api=b["api"], token=b["token"], user=b.get("user"))
                save_config(cfg)
                return self._send(200, {"paired": True})
            if self.path == "/open":
                if not self._origin_ok():
                    return self._send(403, {"detail": "open from Dolly's page"})
                api = self._api()
                if api is None:
                    return self._send(409, {"detail": "not paired"})
                b = self._body()
                with _lock:
                    out = checkout(api, b["project"], b["path"])
                if not b.get("no_launch"):
                    open_in_blender(out["file"])
                return self._send(200, out)
            if self.path in ("/scriv/open", "/scriv/sync"):  # the script in Scrivener
                if not self._origin_ok():
                    return self._send(403, {"detail": "from Dolly's page"})
                api = self._api()
                if api is None:
                    return self._send(409, {"detail": "not paired"})
                b = self._body()
                with _lock:
                    if self.path == "/scriv/sync":
                        return self._send(200, sync_scriv(api, b["project"], b["path"], b.get("message", ""), b.get("script")))
                    out = checkout_scriv(api, b["project"], b["path"], b.get("script"))
                if not b.get("no_launch"):
                    open_in_scrivener(out["folder"])
                return self._send(200, out)
            if self.path == "/export":                      # a scene to DaVinci Resolve
                if not self._origin_ok():
                    return self._send(403, {"detail": "export from Dolly's page"})
                api = self._api()
                if api is None:
                    return self._send(409, {"detail": "not paired"})
                b = self._body()
                with _lock:
                    return self._send(200, export_scene(api, b["project"], b["scene_id"], reveal=not b.get("no_reveal")))
            if self.path == "/save":                        # from the Blender add-on
                if self.headers.get("X-Dolly-Key") != load_config()["local_key"]:
                    return self._send(403, {"detail": "bad key"})
                api = self._api()
                if api is None:
                    return self._send(409, {"detail": "The helper isn't paired with Dolly; use Open in Blender from Dolly once."})
                b = self._body()
                with _lock:
                    return self._send(200, save_back(api, b["file"], b.get("message", "")))
        except Exception as err:                            # noqa: BLE001 (report it to the caller)
            return self._send(500, {"detail": str(err)})
        self._send(404, {"detail": "not found"})


def main() -> None:
    load_config()
    WORKDIR.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Dolly helper on http://127.0.0.1:{PORT} · working copies in {WORKDIR}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
