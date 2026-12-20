"""Claude through Claude Code headless (`claude -p`), so every Claude use in Dolly can bill to the owner's Claude
subscription (a CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`, in the dolly-claude-oauth Modal secret) instead of
API credit. With the token present the API key is removed from Claude Code's environment, since an API key would
take precedence over the subscription."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

BINARY = os.environ.get("DOLLY_CLAUDE", "claude")


def claude_env() -> dict:
    env = dict(os.environ)
    if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        env.pop("ANTHROPIC_API_KEY", None)
    return env


def has_auth() -> bool:
    return bool(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY"))


def ask_json(prompt: str, schema: dict, *, files_dir: Path | None = None, model: str = "claude-opus-5-5",
             timeout: int = 1200) -> tuple[dict, dict]:
    """One structured answer. With ``files_dir`` Claude may Read the files in it (images included) and nothing else.
    Returns (answer, meta) where meta has cost and token usage."""
    if not has_auth():
        raise RuntimeError("No Claude credentials: add CLAUDE_CODE_OAUTH_TOKEN (dolly-claude-oauth) or ANTHROPIC_API_KEY to Modal.")
    cmd = [BINARY, "-p", prompt, "--output-format", "json", "--json-schema", json.dumps(schema),
           "--no-session-persistence", "--model", model]
    cmd += ["--tools", "Read", "--allowedTools", "Read"] if files_dir else ["--tools", ""]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=claude_env(), cwd=str(files_dir) if files_dir else None)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError(f"Claude Code gave no JSON ({r.returncode}): {(r.stderr or r.stdout)[-1200:]}") from None
    if out.get("is_error") or out.get("structured_output") is None:
        raise RuntimeError(f"Claude Code: {out.get('subtype')}: {str(out.get('result'))[:800]}")
    u = out.get("usage") or {}
    return out["structured_output"], {"cost_usd": out.get("total_cost_usd"), "input_tokens": u.get("input_tokens"),
                                      "output_tokens": u.get("output_tokens"), "via": "claude_code"}
