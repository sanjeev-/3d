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
        parser.add_argument("--noreload", action="store_true", help="don't restart when code changes (DEBUG only)")

    def handle(self, once=False, stuck_every=30, noreload=False, **opts):
        from django.conf import settings
        if settings.DEBUG and not once and not noreload:
            # like runserver: restart on code changes, so a long-running consumer never applies events with stale code
            from django.utils import autoreload
            autoreload.run_with_reloader(self.consume, once=False, stuck_every=stuck_every)
        else:
            self.consume(once=once, stuck_every=stuck_every)

    def consume(self, once=False, stuck_every=30):
        sqs, url = events_queue_from_env()
        self.stdout.write(f"consuming {url.rsplit('/', 1)[-1]}")
        next_check = 0.0
        backoff = 1
        while True:
            try:
                r = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1 if once else 20)
                backoff = 1
            except Exception as e:                        # network blip, expired credentials: wait and retry, don't die
                self.stderr.write(f"receive failed ({e}); retrying in {backoff}s")
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue
            msgs = r.get("Messages", [])
            for m in msgs:
                try:
                    ev = json.loads(m["Body"])
                    if apply_event(ev):
                        self.stdout.write(f"{ev['job_id']} #{ev['seq']:<3} {ev['type']}")
                except Exception as e:                    # leave it on the queue; after 5 receives it goes to the DLQ
                    self.stderr.write(f"failed to apply event: {e}")
                    continue
                try:
                    sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
                except Exception as e:                    # e.g. the receipt expired during a slow batch: it comes back,
                    self.stderr.write(f"couldn't delete a message ({e}); it will be skipped as a duplicate")
            try:
                if time.time() >= next_check:
                    for jid in check_stuck():
                        self.stdout.write(f"{jid} marked by stuck check")
                    next_check = time.time() + stuck_every
            except Exception as e:                        # noqa: BLE001
                self.stderr.write(f"stuck check failed: {e}")
            if once and not msgs:
                return
