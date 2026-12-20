"""Agent providers for Blender work. Only agent harnesses, chosen when you start a job (DOLLY.md section 7.3):

- ClaudeCodeProvider: Claude Code headless (`claude -p`).
- CodexProvider: OpenAI's Codex CLI headless (`codex exec`).
- ScriptedProvider: calls the tools in a fixed order. For tests and for exercising the pipeline without a harness.

Both harnesses get exactly Dolly's Blender tools through the Dolly MCP server (dolly_worker/mcp_server.py), with
their own built-in tools (shell, file edits) switched off, so they can't read the container's credentials. The raw
model APIs are not used for Blender work.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .claude_cli import claude_env, has_auth

TOOL_NAMES = ("inspect_file", "set_material_input", "run_bpy", "render_preview")
COMPUTER_TOOL_NAMES = ("screenshot", "click", "drag", "scroll", "type_text", "key", "save_file")
# environment the Dolly MCP server needs (S3 + Modal for remote renders, Blender path); nothing else is passed
MCP_ENV_KEYS = ("PATH", "HOME", "LANG", "PYTHONPATH", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
                "AWS_DEFAULT_REGION", "DOLLY_BUCKET", "DOLLY_PREFIX", "DOLLY_AWS_PROFILE", "DOLLY_REMOTE_RENDER",
                "DOLLY_BLENDER", "NVIDIA_DRIVER_CAPABILITIES", "__EGL_VENDOR_LIBRARY_DIRS")


@dataclass
class AgentResult:
    summary: str
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    stopped: Optional[str] = None
    transcript: List[str] = field(default_factory=list)


def mcp_server_spec(ctx: dict, log: Path) -> dict:
    """How a harness launches the Dolly MCP server for this job."""
    env = {k: v for k, v in os.environ.items() if k in MCP_ENV_KEYS or k.startswith("MODAL_")}
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(Path(__file__).resolve().parents[1]), env.get("PYTHONPATH")]))
    if ctx.get("inputs_file"):
        env["DOLLY_JOB_INPUTS"] = str(ctx["inputs_file"])
    args = ["-m", "dolly_worker.mcp_server", "--root", str(ctx["root"]), "--target", ctx["target"],
            "--view", ctx["view"], "--log", str(log)]
    if ctx.get("computer_use"):
        args.append("--computer-use")
    return {"command": sys.executable, "args": args, "env": env}


def _load_log(log: Path, ctx: dict):
    if log.exists() and ctx.get("ws") is not None:
        ctx["ws"].log = json.loads(log.read_text())


class ClaudeCodeProvider:
    """Claude Code headless. --tools "" turns its built-in tools off; only Dolly's MCP tools are allowed."""
    name = "claude_code"

    def __init__(self, model: str | None = None, cost_cap_usd: float = 3.0, binary: str = "claude"):
        self.model, self.cost_cap, self.binary = model, cost_cap_usd, binary

    def command(self, system: str, task: str, mcp_config: str, computer_use: bool = False) -> list:
        names = TOOL_NAMES + (COMPUTER_TOOL_NAMES if computer_use else ())
        cmd = [self.binary, "-p", task, "--output-format", "stream-json", "--verbose",
               "--mcp-config", mcp_config, "--strict-mcp-config", "--tools", "",
               "--allowedTools", ",".join(f"mcp__dolly__{t}" for t in names),
               "--append-system-prompt", system, "--max-budget-usd", f"{self.cost_cap:.2f}",
               "--no-session-persistence"]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def run(self, system, task, tools, on_turn, ctx=None) -> AgentResult:
        if not ctx:
            raise RuntimeError("Claude Code needs the job's working directory")
        res = AgentResult(summary="")
        with tempfile.TemporaryDirectory() as td:
            cfg, log = Path(td) / "mcp.json", Path(td) / "steps.json"
            cfg.write_text(json.dumps({"mcpServers": {"dolly": mcp_server_spec(ctx, log)}}))
            proc = subprocess.Popen(self.command(system, task, str(cfg), bool(ctx.get("computer_use"))),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, env=claude_env(), cwd=td)
            final = None
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("type") == "assistant":
                    res.turns += 1
                    text = " ".join(b.get("text", "") for b in ev.get("message", {}).get("content", [])
                                    if b.get("type") == "text").strip()
                    if text:
                        res.transcript.append(text)
                    on_turn(res)
                elif ev.get("type") == "result":
                    final = ev
            proc.wait()
            _load_log(log, ctx)
            if final is None:
                raise RuntimeError(f"Claude Code exited ({proc.returncode}) without a result: {proc.stderr.read()[-1500:]}")
            res.cost_usd = float(final.get("total_cost_usd") or 0)
            u = final.get("usage") or {}
            res.input_tokens, res.output_tokens = u.get("input_tokens", 0), u.get("output_tokens", 0)
            res.summary = final.get("result") or (res.transcript[-1] if res.transcript else "")
            if final.get("is_error"):
                res.stopped = final.get("subtype") or "Claude Code reported an error"
        return res


def _toml_str(s: str) -> str:
    return json.dumps(s)                                    # a JSON string is a valid TOML basic string


class CodexProvider:
    """OpenAI's Codex CLI headless. Shell tools are disabled; Dolly's MCP tools are the only way to touch the file.
    Codex reports tokens, not dollars, so the job shows tokens."""
    name = "codex"

    def __init__(self, model: str | None = "gpt-6.3-astra", binary: str = "codex"):
        self.model, self.binary = model, binary

    def command(self, task: str, workdir: str, last_message: str) -> list:
        cmd = [self.binary, "exec", "--json", "--ephemeral", "--skip-git-repo-check", "--ignore-rules",
               "-s", "read-only", "--disable", "shell_tool", "--disable", "unified_exec",
               "-C", workdir, "-o", last_message]
        if self.model:
            cmd += ["-m", self.model]
        return cmd + [task]

    def config_toml(self, server: dict) -> str:
        lines = ["[mcp_servers.dolly]", f"command = {_toml_str(server['command'])}",
                 "args = [" + ", ".join(_toml_str(a) for a in server["args"]) + "]",
                 "startup_timeout_sec = 240", "tool_timeout_sec = 900", "", "[mcp_servers.dolly.env]"]   # GUI Blender takes a while
        lines += [f"{k} = {_toml_str(v)}" if k.isidentifier() else f"{_toml_str(k)} = {_toml_str(v)}"
                  for k, v in server["env"].items()]
        return "\n".join(lines) + "\n"

    def run(self, system, task, tools, on_turn, ctx=None) -> AgentResult:
        if not ctx:
            raise RuntimeError("Codex needs the job's working directory")
        res = AgentResult(summary="")
        with tempfile.TemporaryDirectory() as td:
            home, work = Path(td) / "codex-home", Path(td) / "work"
            home.mkdir(); work.mkdir()
            log, last = Path(td) / "steps.json", Path(td) / "last.txt"
            (home / "config.toml").write_text(self.config_toml(mcp_server_spec(ctx, log)))
            (work / "AGENTS.md").write_text(system)        # Codex reads AGENTS.md as its instructions
            env = dict(os.environ, CODEX_HOME=str(home))
            key = os.environ.get("OPENAI_API_KEY", "")
            if key:                                         # key via stdin, never on a command line
                subprocess.run([self.binary, "login", "--with-api-key"], input=key, text=True, env=env,
                               capture_output=True, check=True)
            proc = subprocess.Popen(self.command(task, str(work), str(last)), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=env, cwd=str(work))
            failed = None
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                kind = ev.get("type", "")
                item = ev.get("item") or {}
                if kind == "item.completed" and item.get("type") in ("agent_message", "mcp_tool_call"):
                    res.turns += 1
                    if item.get("type") == "agent_message" and item.get("text"):
                        res.transcript.append(item["text"])
                    on_turn(res)
                elif kind == "turn.completed":
                    u = ev.get("usage") or {}
                    res.input_tokens += u.get("input_tokens", 0) or 0
                    res.output_tokens += u.get("output_tokens", 0) or 0
                elif kind in ("turn.failed", "error"):
                    failed = (ev.get("error") or {}).get("message") or ev.get("message") or kind
            proc.wait()
            _load_log(log, ctx)
            res.summary = (last.read_text().strip() if last.exists() else "") or (res.transcript[-1] if res.transcript else "")
            if failed:
                res.stopped = f"Codex: {failed}"
            elif proc.returncode != 0 and not res.summary:
                raise RuntimeError(f"Codex exited ({proc.returncode}): {proc.stderr.read()[-1500:]}")
        return res


class ScriptedProvider:
    """steps: [(tool_name, {args}), ...]; the final summary is ``summary``."""
    name = "scripted"

    def __init__(self, steps: list, summary: str = "Scripted run finished."):
        self.steps, self.final = steps, summary

    def run(self, system, task, tools, on_turn, ctx=None) -> AgentResult:
        by_name = {t.name: t for t in tools}
        res = AgentResult(summary=self.final)
        for name, args in self.steps:
            out = by_name[name].call(args)
            res.turns += 1
            res.transcript.append(f"{name}: {out if isinstance(out, str) else '[image]'}"[:500])
            on_turn(res)
        return res


PROVIDERS = ("claude_code", "codex", "scripted")


def provider_from(spec: dict):
    spec = spec or {"kind": "claude_code"}
    kind = spec.get("kind", "claude_code")
    if kind == "scripted":
        return ScriptedProvider(spec.get("steps", []), spec.get("summary", "Scripted run finished."))
    if kind == "claude_code":
        if not has_auth():
            raise RuntimeError("No Claude credentials for Claude Code: add CLAUDE_CODE_OAUTH_TOKEN (the dolly-claude-oauth "
                               "Modal secret) or an API key (dolly-anthropic).")
        return ClaudeCodeProvider(model=spec.get("model") or None, cost_cap_usd=float(spec.get("cost_cap_usd", 3.0)))
    if kind == "codex":
        if not os.environ.get("OPENAI_API_KEY"):
            raise RuntimeError("No OpenAI API key for Codex: add it to the dolly-openai Modal secret.")
        return CodexProvider(model=spec.get("model") or "gpt-6.3-astra")
    raise ValueError(f"unknown agent {kind!r}; choose one of {', '.join(PROVIDERS)}")
