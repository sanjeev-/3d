"""What every Dolly worker uses to report back: ordered events to the SQS FIFO queue, and its S3 inbox.

Workers never call the Django API (in local development it runs on a Mac that Modal can't reach). Configuration comes
from the ``dolly-<env>-aws`` Modal secret: DOLLY_EVENTS_QUEUE, DOLLY_BUCKET, DOLLY_PREFIX and AWS credentials.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from contextlib import contextmanager


class Cancelled(Exception):
    pass


class Reporter:
    def __init__(self, job_id: str):
        import boto3
        self.job_id, self.seq = job_id, 0
        self.queue = os.environ["DOLLY_EVENTS_QUEUE"]
        self.bucket, self.prefix = os.environ["DOLLY_BUCKET"], os.environ["DOLLY_PREFIX"]
        self.sqs, self.s3 = boto3.client("sqs"), boto3.client("s3")

    def emit(self, event_type: str, /, **data) -> None:
        """Positional-only event type, so any data key (``kind``, ``type``...) is allowed."""
        self.seq += 1
        ev = {"job_id": self.job_id, "seq": self.seq, "type": event_type, "ts": time.time(), "data": data}
        self.sqs.send_message(QueueUrl=self.queue, MessageBody=json.dumps(ev, default=str),
                              MessageGroupId=self.job_id, MessageDeduplicationId=f"{self.job_id}-{self.seq}")

    def heartbeat(self, message: str = "", progress: float | None = None) -> None:
        self.emit("heartbeat", message=message, **({"progress": progress} if progress is not None else {}))

    def inbox(self) -> list[dict]:
        """Messages sent to this job since the last check (and removes them). Raises Cancelled on a cancel."""
        key = f"{self.prefix}jobs/{self.job_id}/inbox/"
        items = sorted(self.s3.list_objects_v2(Bucket=self.bucket, Prefix=key).get("Contents", []),
                       key=lambda x: x["Key"])
        out = []
        for it in items:
            msg = json.loads(self.s3.get_object(Bucket=self.bucket, Key=it["Key"])["Body"].read())
            self.s3.delete_object(Bucket=self.bucket, Key=it["Key"])
            if msg.get("type") == "cancel":
                raise Cancelled(msg.get("by") or "")
            self.emit("message_received", text=msg.get("text"))
            out.append(msg)
        return out


@contextmanager
def job(job_id: str, **started_data):
    """Wrap a job body: emits started, then done/failed/cancelled. Yield the Reporter; set .result for the done event."""
    import modal
    r = Reporter(job_id)
    r.result = {}
    r.emit("started", modal_call_id=modal.current_function_call_id(), **started_data)
    try:
        yield r
    except Cancelled as c:
        r.emit("cancelled", by=str(c), message="cancelled")
        return
    except Exception as e:
        r.emit("failed", error=f"{type(e).__name__}: {e}", traceback=traceback.format_exc()[-4000:],
               message="failed")
        raise
    r.emit("done", message="done", **r.result)
