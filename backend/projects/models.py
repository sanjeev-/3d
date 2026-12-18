"""Postgres index of what lives in S3. Every row here can be rebuilt with ``manage.py reindex``; never treat it as the
source of truth."""
from django.db import models

from accounts.models import Org


class Project(models.Model):
    slug = models.SlugField(primary_key=True, max_length=100)    # = the S3 project id
    org = models.ForeignKey(Org, on_delete=models.PROTECT, related_name="projects")
    title = models.CharField(max_length=200)
    head_revision = models.PositiveIntegerField(null=True)
    indexed_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.slug


class Revision(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    parent = models.PositiveIntegerField(null=True)
    message = models.TextField()
    author = models.CharField(max_length=200)
    created = models.DateTimeField()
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
