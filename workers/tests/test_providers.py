"""The Claude Code, Codex and MCP paths, on a real copy of Viktor with local Blender. No API keys needed."""
import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from dolly_worker.agent import make_tools, run_agent_job
from dolly_worker.blender import Workspace
from dolly_worker.providers import TOOL_NAMES, ClaudeCodeProvider, CodexProvider

from .test_agent import VIKTOR, LocalStore, Recorder

pytestmark = pytest.mark.skipif(not VIKTOR.exists() or not Path(os.environ["DOLLY_BLENDER"]).exists(),
                                reason="needs the POC project and a local Blender")
WORKERS = Path(__file__).resolve().parents[1]


def viktor_ws(tmp_path):
    store = LocalStore(tmp_path / "blobs"); h, _ = store.put_file(VIKTOR)
    root = tmp_path / "root"; store.materialize({"characters/viktor/viktor.blend": h}, root)
    return Workspace(root, "characters/viktor/viktor.blend")


def test_mcp_server_serves_the_same_tools(tmp_path):
    """The real Dolly MCP server over stdio, driven by an MCP client the way Claude Code does."""
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    ws = viktor_ws(tmp_path)
    log = tmp_path / "steps.json"
    params = StdioServerParameters(command=sys.executable, args=["-m", "dolly_worker.mcp_server", "--root", str(ws.root),
                                   "--target", ws.target, "--log", str(log)], cwd=str(WORKERS),
                                   env={**os.environ, "PYTHONPATH": str(WORKERS)})

    async def go():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = sorted(t.name for t in (await s.list_tools()).tools)
                info = await s.call_tool("inspect_file", {})
                setr = await s.call_tool("set_material_input", {"material": "Viktor brows", "node": "scene light shade",
                                                                "input": "A", "value": "#b5512a"})
                img = await s.call_tool("render_preview", {})
                return names, info, setr, img

    names, info, setr, img = asyncio.run(go())
    assert names == ["inspect_file", "render_preview", "run_bpy", "set_material_input"]
    assert "Viktor brows" in info.content[0].text
    assert "Saved" in setr.content[0].text
    assert any(c.type == "image" and c.mime_type == "image/png" for c in img.content)
    assert ws.changed and "Viktor brows" in json.loads(log.read_text())[0]["why"]


def test_claude_code_command_only_allows_dolly_tools():
    cmd = ClaudeCodeProvider(model="claude-opus-5-5", cost_cap_usd=2.5).command("SYS", "TASK", "/tmp/mcp.json")
    assert cmd[:3] == ["claude", "-p", "TASK"]
    assert cmd[cmd.index("--tools") + 1] == ""                       # no Bash, Edit, Read...
    assert cmd[cmd.index("--allowedTools") + 1] == ",".join(f"mcp__dolly__{t}" for t in TOOL_NAMES)
    assert "--strict-mcp-config" in cmd and cmd[cmd.index("--max-budget-usd") + 1] == "2.50"
    assert cmd[cmd.index("--output-format") + 1] == "stream-json" and cmd[cmd.index("--model") + 1] == "claude-opus-5-5"


def test_claude_code_stream_is_parsed(tmp_path):
    """A stand-in `claude` that emits Claude Code's stream-json shape and writes the MCP step log."""
    fake = tmp_path / "claude"
    fake.write_text(f"""#!{sys.executable}
import json, sys
cfg = json.load(open(sys.argv[sys.argv.index("--mcp-config") + 1]))
log = cfg["mcpServers"]["dolly"]["args"][-1]
json.dump([{{"why": "set brows", "changed": ["materials:Viktor brows"], "added": [], "removed": []}}], open(log, "w"))
print(json.dumps({{"type": "system", "subtype": "init"}}))
print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "text", "text": "Looking at the file."}}]}}}}))
print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "tool_use", "name": "mcp__dolly__inspect_file"}}]}}}}))
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": "Brows are auburn.",
                  "total_cost_usd": 0.31, "usage": {{"input_tokens": 1200, "output_tokens": 300}}}}))
""")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    ws = viktor_ws(tmp_path)
    turns = []
    res = ClaudeCodeProvider(binary=str(fake)).run("sys", "task", [], lambda r: turns.append(r.turns),
                                                   {"root": ws.root, "target": ws.target, "view": "three_quarter", "ws": ws})
    assert res.summary == "Brows are auburn." and res.cost_usd == 0.31 and res.turns == 2 and turns == [1, 2]
    assert ws.log[0]["why"] == "set brows"


def test_agent_job_renders_remotely_when_there_is_no_gpu(tmp_path, monkeypatch):
    """On Modal the agent runs on CPU; every render goes to the GPU function. Here a fake 'GPU' renders locally."""
    monkeypatch.setenv("DOLLY_REMOTE_RENDER", "1")
    store = LocalStore(tmp_path / "blobs"); h, _ = store.put_file(VIKTOR)
    calls = []

    def fake_factory(store_, inputs, target):
        def render(blend, view, engine, size, frame=None, camera=None):
            calls.append((Path(blend).name, view, size))
            return Workspace(Path(blend).parents[2], target).preview("x", view=view, engine="WORKBENCH", size=(160, 200)).read_bytes()
        return render

    monkeypatch.setattr("dolly_worker.remote_render.make_remote_renderer", fake_factory)
    target = "characters/viktor/viktor.blend"
    steps = [("set_material_input", {"material": "Viktor brows", "node": "scene light shade", "input": "A", "value": "#b5512a"}),
             ("render_preview", {})]
    out = run_agent_job(reporter=Recorder(), store=store, kind="character", target=target, inputs={target: h}, spec={},
                        instructions="auburn brows", provider={"kind": "scripted", "steps": steps})
    assert out["changed"] and len(calls) == 3                         # before, the agent's check, after


def test_codex_command_has_no_shell_and_config_registers_dolly(tmp_path):
    p = CodexProvider(model="gpt-6.3-astra")
    cmd = p.command("TASK", "/w", "/w/last.txt")
    assert cmd[:2] == ["codex", "exec"] and cmd[-1] == "TASK"
    assert "--json" in cmd and "--ephemeral" in cmd and cmd[cmd.index("-s") + 1] == "read-only"
    disabled = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--disable"]
    assert set(disabled) == {"shell_tool", "unified_exec"}               # no shell: Dolly's tools only
    assert cmd[cmd.index("-m") + 1] == "gpt-6.3-astra"
    toml = p.config_toml({"command": "/usr/bin/python3", "args": ["-m", "dolly_worker.mcp_server", "--root", "/r"],
                          "env": {"PYTHONPATH": "/w", "__EGL_VENDOR_LIBRARY_DIRS": "/e"}})
    import tomllib
    cfg = tomllib.loads(toml)
    assert cfg["mcp_servers"]["dolly"]["command"] == "/usr/bin/python3"
    assert cfg["mcp_servers"]["dolly"]["args"][:2] == ["-m", "dolly_worker.mcp_server"]
    assert cfg["mcp_servers"]["dolly"]["env"] == {"PYTHONPATH": "/w", "__EGL_VENDOR_LIBRARY_DIRS": "/e"}


def test_codex_stream_is_parsed(tmp_path, monkeypatch):
    """A stand-in `codex` that checks its setup and emits Codex's JSONL event shape."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    fake = tmp_path / "codex"
    fake.write_text(f"""#!{sys.executable}
import json, os, sys, tomllib
from pathlib import Path
home = Path(os.environ["CODEX_HOME"])
if sys.argv[1] == "login":
    (home / "auth.json").write_text(json.dumps({{"key_len": len(sys.stdin.read())}})); sys.exit(0)
assert (home / "auth.json").exists(), "login must run first"
cfg = tomllib.loads((home / "config.toml").read_text())
log = cfg["mcp_servers"]["dolly"]["args"][-1]
work = Path(sys.argv[sys.argv.index("-C") + 1])
assert "character artist" in (work / "AGENTS.md").read_text()
json.dump([{{"why": "set brows", "changed": [], "added": [], "removed": []}}], open(log, "w"))
for ev in [{{"type": "thread.started", "thread_id": "t1"}}, {{"type": "turn.started"}},
           {{"type": "item.completed", "item": {{"id": "i0", "type": "reasoning", "text": "thinking"}}}},
           {{"type": "item.completed", "item": {{"id": "i1", "type": "mcp_tool_call", "server": "dolly", "tool": "inspect_file", "status": "completed"}}}},
           {{"type": "item.completed", "item": {{"id": "i2", "type": "agent_message", "text": "Brows are auburn."}}}},
           {{"type": "turn.completed", "usage": {{"input_tokens": 1500, "cached_input_tokens": 200, "output_tokens": 400}}}}]:
    print(json.dumps(ev))
Path(sys.argv[sys.argv.index("-o") + 1]).write_text("Brows are auburn.")
""")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    ws = viktor_ws(tmp_path)
    from dolly_worker.agent import SCOPE, SYSTEM
    res = CodexProvider(binary=str(fake)).run(SYSTEM["character"].format(scope=SCOPE), "task", [], lambda r: None,
                                              {"root": ws.root, "target": ws.target, "view": "three_quarter", "ws": ws})
    assert res.summary == "Brows are auburn." and res.turns == 2 and res.stopped is None
    assert (res.input_tokens, res.output_tokens) == (1500, 400) and ws.log[0]["why"] == "set brows"


def test_computer_use_adds_screen_tools_to_the_harnesses(tmp_path):
    from dolly_worker.providers import COMPUTER_TOOL_NAMES, mcp_server_spec
    plain = ClaudeCodeProvider().command("S", "T", "/c.json")
    cu = ClaudeCodeProvider().command("S", "T", "/c.json", computer_use=True)
    allowed = lambda cmd: cmd[cmd.index("--allowedTools") + 1].split(",")
    assert not any(t.endswith("__screenshot") for t in allowed(plain))
    assert {f"mcp__dolly__{t}" for t in COMPUTER_TOOL_NAMES} <= set(allowed(cu))
    ctx = {"root": tmp_path, "target": "x.blend", "view": "three_quarter"}
    assert "--computer-use" not in mcp_server_spec(ctx, tmp_path / "l")["args"]
    assert "--computer-use" in mcp_server_spec(dict(ctx, computer_use=True), tmp_path / "l")["args"]
