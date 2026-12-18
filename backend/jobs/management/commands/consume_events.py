import json
import time

from django.core.management.base import BaseCommand

from dolly_core.config import events_queue_from_env
from jobs.services import apply_event, check_stuck


class Command(BaseCommand):
    help = "Consume job events from SQS into Postgres, and check for stuck jobs. Runs until stopped."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="drain what's queued, check once, then exit")
        parser.add_argument("--stuck-every", type=int, default=30, help="seconds between stuck checks")

    def handle(self, once=False, stuck_every=30, **opts):
        sqs, url = events_queue_from_env()
        self.stdout.write(f"consuming {url.rsplit('/', 1)[-1]}")
        next_check = 0.0
        while True:
            r = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1 if once else 20)
            msgs = r.get("Messages", [])
            for m in msgs:
                try:
                    ev = json.loads(m["Body"])
                    if apply_event(ev):
                        self.stdout.write(f"{ev['job_id']} #{ev['seq']:<3} {ev['type']}")
                except Exception as e:                    # leave it on the queue; after 5 receives it goes to the DLQ
                    self.stderr.write(f"failed to apply event: {e}")
                    continue
                sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
            if time.time() >= next_check:
                for jid in check_stuck():
                    self.stdout.write(f"{jid} marked by stuck check")
                next_check = time.time() + stuck_every
            if once and not msgs:
                return
