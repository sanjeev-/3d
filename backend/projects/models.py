"""Projects and their revisions. Postgres is the source of truth; S3 holds the file contents (blobs) by hash."""
from django.db import models

from accounts.models import Org


class Project(models.Model):
    slug = models.SlugField(primary_key=True, max_length=100)
    org = models.ForeignKey(Org, on_delete=models.PROTECT, related_name="projects")
    title = models.CharField(max_length=200)
    head_revision = models.PositiveIntegerField(null=True)
    # local only: the .scriv on this Mac that Save to Scrivener writes to (Dolly never guesses it)
    scrivener_path = models.CharField(max_length=1000, blank=True)
    # project settings (Meta); unset keys take the defaults in projects.settings.DEFAULTS
    settings = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.slug


class Revision(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    parent = models.PositiveIntegerField(null=True)
    message = models.TextField()
    author = models.CharField(max_length=200)
    created = models.DateTimeField(auto_now_add=True)
    file_count = models.PositiveIntegerField()
    meta = models.JSONField(default=dict)

    class Meta:
        unique_together = [("project", "number")]
        ordering = ["-number"]


class RevisionFile(models.Model):
    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="files")
    path = models.CharField(max_length=1024)
    sha256 = models.CharField(max_length=64)
    # top-level area of the project tree (scenes, characters, settings, screenplay, ...), for cheap filtering
    area = models.CharField(max_length=64, db_index=True)

    class Meta:
        unique_together = [("revision", "path")]
        indexes = [models.Index(fields=["sha256"])]
