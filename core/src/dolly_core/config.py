"""Build a Store from the environment. One place, shared by the CLI, Django and workers.

DOLLY_BUCKET       (default 12thststudio-3d)
DOLLY_PREFIX       (default dolly-dev/)
DOLLY_AWS_PROFILE  named AWS profile to use (default dolly-dev). Set it to "" to use the default credential chain,
                   e.g. an ECS task role or the Modal secret's env vars.
"""
from __future__ import annotations

import os

import boto3

from .storage import Store


def store_from_env() -> Store:
    profile = os.environ.get("DOLLY_AWS_PROFILE", "dolly-dev")
    if profile:
        # A profile must win over stray AWS_* env vars (which may be account-root keys): build the session from the
        # profile explicitly so boto3 doesn't prefer the environment.
        session = boto3.Session(profile_name=profile)
    else:
        session = boto3.Session()
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
    return Store(session.client("s3", region_name=region), os.environ.get("DOLLY_BUCKET", "12thststudio-3d"),
                 os.environ.get("DOLLY_PREFIX", "dolly-dev/"))
