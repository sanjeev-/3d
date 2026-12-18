from django.db import models

from jobs.models import Job
from projects.models import Project


class DerivedFile(models.Model):
    """A cached derivative of one source file (by hash): its preview render or inspection. Regenerated on demand."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="derived")
    source_hash = models.CharField(max_length=64, db_index=True)
    kind = models.CharField(max_length=20)              # preview | inspect
    blob = models.CharField(max_length=64)
    job = models.ForeignKey(Job, null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "source_hash", "kind"], name="one_derivative_per_kind")]


class Shot(models.Model):
    """One shot of a script scene: a contiguous range of the scene's script elements (the script stays the source of
    truth) and, once created, the shot file scenes/<slug>/<slug>.blend."""
    class Status(models.TextChoices):
        PROPOSED = "proposed"
        APPROVED = "approved"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="shots")
    scene_id = models.UUIDField(db_index=True)                 # ScriptScene.dolly_id (stable across imports)
    order = models.PositiveIntegerField()
    slug = models.SlugField(max_length=80)
    start = models.PositiveIntegerField()                      # element positions in the scene, inclusive
    end = models.PositiveIntegerField()
    text_hash = models.CharField(max_length=64)                # of those elements when the shot was saved
    title = models.CharField(max_length=300, blank=True)
    size = models.CharField(max_length=40, blank=True)
    characters = models.JSONField(default=list, blank=True)
    description = models.TextField(blank=True)
    frames = models.PositiveIntegerField(default=48)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PROPOSED)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["scene_id", "order"]
        constraints = [models.UniqueConstraint(fields=["project", "slug"], name="one_shot_per_slug")]
