import json
import os
import stat

import pytest

from dolly_worker import claude_cli


def fake_claude(tmp_path, body: dict):
    exe = tmp_path / "claude"
    exe.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                   "print(json.dumps(dict(" + repr(body) + ", seen_api_key=bool(os.environ.get('ANTHROPIC_API_KEY')), argv=sys.argv[1:])))\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def test_subscription_token_wins_over_the_api_key(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-api")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth")
    assert "ANTHROPIC_API_KEY" not in claude_cli.claude_env() and claude_cli.claude_env()["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth"
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN")
    assert claude_cli.claude_env()["ANTHROPIC_API_KEY"] == "sk-api"


def test_ask_json_reads_structured_output(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-api")
    monkeypatch.setattr(claude_cli, "BINARY", str(fake_claude(tmp_path, {"is_error": False, "structured_output": {"ok": 1},
                                                                         "total_cost_usd": 0.01, "usage": {"input_tokens": 5}})))
    files = tmp_path / "files"; files.mkdir()
    out, meta = claude_cli.ask_json("hi", {"type": "object"}, files_dir=files)
    assert out == {"ok": 1} and meta["input_tokens"] == 5


def test_ask_json_needs_credentials(monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="No Claude credentials"):
        claude_cli.ask_json("hi", {})
