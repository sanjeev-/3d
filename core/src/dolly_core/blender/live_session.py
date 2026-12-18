"""Runs inside Blender (GUI or background). A tiny local server so the worker can run Python in THIS Blender session,
the same one a computer-use agent sees on screen, instead of separate background processes that would overwrite each
other's work on the same file.

    blender x.blend --python live_session.py -- <port>          # GUI: requests run on the main thread via timers
    blender -b x.blend --python live_session.py -- <port>       # background: serves in a loop (used by tests)

Protocol: one JSON object per line, {"code": "..."} -> {"ok": bool, "output": str, "error": str}. The code runs with
`bpy` imported and may set `result` to return a value. {"code": "__quit__"} stops the server.
"""
import contextlib
import io
import json
import queue
import socket
import sys
import threading
import traceback

import bpy

PORT = int(sys.argv[sys.argv.index("--") + 1])
requests: "queue.Queue[tuple[dict, queue.Queue]]" = queue.Queue()
namespace = {"bpy": bpy, "__name__": "__dolly_live__"}


def execute(req: dict) -> dict:
    buf = io.StringIO()
    namespace.pop("result", None)
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            exec(compile(req["code"], "dolly_live", "exec"), namespace)
        return {"ok": True, "output": buf.getvalue()[-20000:], "result": namespace.get("result")}
    except Exception:
        return {"ok": False, "output": buf.getvalue()[-10000:], "error": traceback.format_exc()[-4000:]}


def handle(conn):
    f = conn.makefile("rwb")
    for line in f:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if req.get("code") == "__quit__":
            f.write(b'{"ok": true, "output": "bye"}\n'); f.flush()
            requests.put(({"__quit__": True}, queue.Queue()))
            return
        reply: queue.Queue = queue.Queue()
        requests.put((req, reply))
        out = reply.get()
        f.write((json.dumps(out, default=str) + "\n").encode()); f.flush()


def accept_loop(server):
    while True:
        conn, _ = server.accept()
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


def drain() -> float | None:
    """Timer callback on Blender's main thread: run queued requests."""
    while not requests.empty():
        req, reply = requests.get()
        if req.get("__quit__"):
            bpy.ops.wm.quit_blender()
            return None
        reply.put(execute(req))
    return 0.05


server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", PORT))
server.listen(4)
threading.Thread(target=accept_loop, args=(server,), daemon=True).start()
print(f"DOLLY_LIVE_READY {PORT}", flush=True)

if bpy.app.background:
    # no event loop in background mode: serve on the main thread until told to quit
    while True:
        req, reply = requests.get()
        if req.get("__quit__"):
            break
        reply.put(execute(req))
else:
    bpy.app.timers.register(drain, first_interval=0.1, persistent=True)
