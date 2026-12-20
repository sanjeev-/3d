"""Production config (docs/DEPLOY.md): `manage.py check --deploy` is clean with the documented settings, and the
load balancer's health check needs no login."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rest_framework.test import APIClient

BACKEND = Path(__file__).resolve().parents[1]


def prod_env(tmp_path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "SECURE_", "DEBUG", "ALLOWED_", "CSRF_", "BEHIND_"))}
    for line in (BACKEND / ".env.prod.example").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            k, _, v = line.partition("=")
            env[k] = v
    env["SECRET_KEY"] = "Xq3v8Lr2pN7mT1kW9zB4cY6hJ0sD5fG8aE2uI7oP3lK9nM1bV4-test-only"
    env["DATABASE_URL"] = f"sqlite:///{tmp_path / 'deploy.db'}"
    return env


def test_check_deploy_is_clean_with_the_documented_settings(tmp_path):
    r = subprocess.run([sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"], cwd=BACKEND,
                       env=prod_env(tmp_path), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no issues" in r.stdout


def test_check_deploy_catches_an_insecure_config(tmp_path):
    env = dict(prod_env(tmp_path), SECURE_SSL_REDIRECT="false", SECURE_COOKIES="false")
    r = subprocess.run([sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"], cwd=BACKEND,
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode != 0 and "security.W008" in r.stderr + r.stdout


def test_env_docs_cover_every_setting():
    doc = (BACKEND.parent / "docs/DEPLOY.md").read_text()
    names = [l.partition("=")[0] for l in (BACKEND / ".env.prod.example").read_text().splitlines() if l.strip() and not l.startswith("#")]
    missing = [n for n in names if f"`{n}`" not in doc]
    assert not missing, f"not documented in docs/DEPLOY.md: {missing}"


@pytest.mark.django_db
def test_health_needs_no_login():
    r = APIClient().get("/api/health/")
    assert r.status_code == 200 and r.json() == {"ok": True, "db": True}
