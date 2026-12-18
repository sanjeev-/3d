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


def session_from_env() -> boto3.Session:
    profile = os.environ.get("DOLLY_AWS_PROFILE", "dolly-dev")
    # A profile must win over stray AWS_* env vars (which may be account-root keys): build the session from the
    # profile explicitly so boto3 doesn't prefer the environment.
    return boto3.Session(profile_name=profile) if profile else boto3.Session()


def region() -> str:
    return os.environ.get("AWS_DEFAULT_REGION", "us-east-1")


def store_from_env() -> Store:
    return Store(session_from_env().client("s3", region_name=region()), os.environ.get("DOLLY_BUCKET", "12thststudio-3d"),
                 os.environ.get("DOLLY_PREFIX", "dolly-dev/"))


def events_queue_from_env():
    """(sqs client, queue url) for the job events FIFO queue."""
    sqs = session_from_env().client("sqs", region_name=region())
    url = os.environ.get("DOLLY_EVENTS_QUEUE") or sqs.get_queue_url(
        QueueName=os.environ.get("DOLLY_EVENTS_QUEUE_NAME", "dolly-dev-events.fifo"))["QueueUrl"]
    return sqs, url
