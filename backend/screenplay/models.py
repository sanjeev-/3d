"""The project's screenplay as Dolly knows it: each import from Scrivener is a snapshot; the latest is current.

Scenes keep a stable ``dolly_id`` across imports (matched by heading, content and position), so the beat sheet, shots
and later the scene workspace can point at a scene even as the writer edits it in Scrivener.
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


class BeatSheet(models.Model):
    project = models.OneToOneField(Project, on_delete=models.CASCADE, related_name="beat_sheet")
    framework = models.CharField(max_length=40, default="three_act")
    beats = models.JSONField(default=list)     # [{"key", "name", "description", "notes", "scenes": [dolly_id, ...]}]
    updated = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
