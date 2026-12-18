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
