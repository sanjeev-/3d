import uuid

from django.conf import settings
from django.db import models

from projects.models import Project


def new_job_id():
    return "job-" + uuid.uuid4().hex[:12]


class Job(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        STUCK = "stuck"
        WAITING_APPROVAL = "waiting_approval"
        DONE = "done"
        FAILED = "failed"
        CANCELLED = "cancelled"

    FINISHED = {Status.DONE, Status.FAILED, Status.CANCELLED}

    id = models.CharField(primary_key=True, max_length=40, default=new_job_id)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="jobs")
    type = models.CharField(max_length=60)                     # e.g. demo.sleep, agent.character, render.look_frame
    target = models.CharField(max_length=200, blank=True)     # e.g. characters/viktor, scenes/sh010
    provider = models.CharField(max_length=60, blank=True)    # agent provider, when relevant
    params = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True)
    finished = models.DateTimeField(null=True)
    last_heartbeat = models.DateTimeField(null=True)
    last_message = models.CharField(max_length=300, blank=True)
    progress = models.FloatField(null=True)                    # 0..1 when the job knows
    modal_call_id = models.CharField(max_length=80, blank=True)
    cancel_requested = models.BooleanField(default=False)
    retry_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL)
    result = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    updated = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-created"]


class JobEvent(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="events")
    seq = models.PositiveIntegerField()                        # per job, assigned by the worker; 0 = recorded by Django
    type = models.CharField(max_length=40)
    ts = models.DateTimeField()
    data = models.JSONField(default=dict)
    received = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ts", "seq", "id"]
        constraints = [models.UniqueConstraint(fields=["job", "seq"], condition=models.Q(seq__gt=0),
                                               name="unique_worker_event_seq")]
