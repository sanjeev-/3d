"""The project's screenplay as Dolly knows it: each import from Scrivener is a snapshot; the latest is current.

Scenes keep a stable ``dolly_id`` across imports (matched by heading, content and position), so shots and the scene
workspace can point at a scene even as the writer edits it in Scrivener. The screenplay itself is the only source of
story structure; Dolly keeps no separate beat sheet.
"""
import uuid

from django.conf import settings
from django.db import models

from projects.models import Project


class ScreenplayImport(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="screenplay_imports")
    revision = models.PositiveIntegerField(null=True)          # project revision the source came from
    source = models.CharField(max_length=300)                  # e.g. POC_Mystery_Reshoot.scriv
    origin = models.CharField(max_length=20)                   # "project" (files already in Dolly) | "upload"
    title = models.CharField(max_length=300)
    created = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    summary = models.JSONField(default=dict)                   # counts: scenes, elements, added, changed, removed...

    class Meta:
        ordering = ["-created", "-id"]


class ScriptScene(models.Model):
    class Change(models.TextChoices):
        FIRST = "first"          # first import: nothing to compare with
        ADDED = "added"
        CHANGED = "changed"
        UNCHANGED = "unchanged"

    imp = models.ForeignKey(ScreenplayImport, on_delete=models.CASCADE, related_name="scenes")
    dolly_id = models.UUIDField(default=uuid.uuid4, db_index=True)
    order = models.PositiveIntegerField()
    heading = models.CharField(max_length=500, blank=True)
    int_ext = models.CharField(max_length=10, blank=True)
    location = models.CharField(max_length=300, blank=True)
    time_of_day = models.CharField(max_length=40, blank=True)
    characters = models.JSONField(default=list)
    text_hash = models.CharField(max_length=64)
    change = models.CharField(max_length=12, choices=Change.choices)
    previous_order = models.PositiveIntegerField(null=True)
    diff = models.JSONField(default=list, blank=True)          # element ops vs the previous import, when changed

    class Meta:
        ordering = ["imp", "order"]


class ScriptElement(models.Model):
    scene = models.ForeignKey(ScriptScene, on_delete=models.CASCADE, related_name="elements")
    order = models.PositiveIntegerField()
    type = models.CharField(max_length=20)
    text = models.TextField()
    lint = models.JSONField(default=list, blank=True)
    source = models.JSONField(null=True, blank=True)           # {"doc", "start", "end"} for Save to Scrivener later

    class Meta:
        ordering = ["scene", "order"]


class RemovedScene(models.Model):
    """A scene present in the previous import but not in this one (kept so the diff can show what went away)."""
    imp = models.ForeignKey(ScreenplayImport, on_delete=models.CASCADE, related_name="removed")
    dolly_id = models.UUIDField()
    heading = models.CharField(max_length=500, blank=True)
    previous_order = models.PositiveIntegerField()


class ScriptFix(models.Model):
    """A script-doctor formatting fix you approved: one element's type and/or text, before -> after. Saved into the
    .scriv by Save to Scrivener (``source`` locates the paragraph in its content.rtf)."""
    class Status(models.TextChoices):
        APPROVED = "approved"            # approved, not yet in Scrivener
        SAVED = "saved"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="script_fixes")
    issue_id = models.CharField(max_length=32)
    kind = models.CharField(max_length=30)
    scene_id = models.UUIDField()
    element = models.PositiveIntegerField()
    before_type = models.CharField(max_length=20)
    before_text = models.TextField()
    after_type = models.CharField(max_length=20)
    after_text = models.TextField()
    source = models.JSONField(null=True)                        # {"doc", "start", "end"} at approval
    message = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.APPROVED)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    approved_at = models.DateTimeField(auto_now_add=True)
    saved_revision = models.PositiveIntegerField(null=True)
    batch = models.CharField(max_length=32, blank=True)          # set when approved with "Approve all like this", for undo

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "issue_id"], name="one_fix_per_issue")]
