"""Changesets: what an agent job proposes. Nothing reaches the project until an item is approved."""
from django.conf import settings
from django.db import models

from jobs.models import Job
from projects.models import Project


class Changeset(models.Model):
    class Status(models.TextChoices):
        OPEN = "open"            # has items waiting for a decision
        CLOSED = "closed"        # every item decided

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="changesets")
    job = models.OneToOneField(Job, null=True, on_delete=models.SET_NULL, related_name="changeset")
    target = models.CharField(max_length=300, blank=True)       # e.g. characters/viktor
    base_revision = models.PositiveIntegerField(null=True)
    summary = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]


class ChangesetItem(models.Model):
    class State(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"
        CONFLICT = "conflict"    # the file changed in the project since the agent started; can't apply blindly

    changeset = models.ForeignKey(Changeset, on_delete=models.CASCADE, related_name="items")
    path = models.CharField(max_length=1024)
    old_hash = models.CharField(max_length=64)
    new_hash = models.CharField(max_length=64)
    summary = models.TextField(blank=True)
    steps = models.JSONField(default=list, blank=True)
    preview_before = models.CharField(max_length=64, blank=True)
    preview_after = models.CharField(max_length=64, blank=True)
    # before/after videos of an animated file (a walk, a shot), rendered by a change.motion job after the proposal
    motion_before = models.CharField(max_length=64, blank=True)
    motion_after = models.CharField(max_length=64, blank=True)
    motion_job = models.ForeignKey(Job, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # motion tests the proposed version adds (a turn, a talk), each filmed by the same job: {key: video hash}
    motion_tests = models.JSONField(default=dict, blank=True)
    # measurements the worker made of the proposed version, report only (e.g. {"motion": dolly_core.motioncheck.compact})
    checks = models.JSONField(default=dict, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    decided_at = models.DateTimeField(null=True, blank=True)
    applied_revision = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
