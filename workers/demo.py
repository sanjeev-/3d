"""Demo job used to exercise the job pipeline (Jobs view, heartbeats, cancel, stuck detection) before real jobs exist.

Deploy: ../.venv-dolly/bin/python -m modal deploy demo.py     (from workers/)
"""
import time

import modal

app = modal.App("dolly-workers")
image = modal.Image.debian_slim(python_version="3.12").pip_install("boto3==1.35.99").add_local_python_source("dolly_worker")


@app.function(image=image, secrets=[modal.Secret.from_name("dolly-dev-aws")], timeout=1800)
def demo_sleep(job_id: str, steps: int = 10, step_seconds: float = 3.0, fail_at: int = 0, go_silent_at: int = 0):
    """Pretend to work: one heartbeat per step. ``fail_at`` raises at that step; ``go_silent_at`` stops sending
    heartbeats from that step (to test stuck detection) while still running."""
    from dolly_worker.events import job
    with job(job_id, steps=steps) as r:
        for i in range(1, steps + 1):
            r.inbox()
            time.sleep(step_seconds)
            if fail_at and i == fail_at:
                raise RuntimeError(f"demo failure at step {i}")
            if go_silent_at and i >= go_silent_at:
                continue
            r.heartbeat(f"step {i} of {steps}", progress=i / steps)
        r.result = {"steps": steps}
