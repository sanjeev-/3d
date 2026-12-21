"""Write every project's current {path: hash} manifest to S3 (commits do this themselves; this backfills)."""
from django.core.management.base import BaseCommand

from dolly_core.config import store_from_env
from projects.models import Project
from projects.revisions import files_at, write_manifest


class Command(BaseCommand):
    help = "Write each project's manifest (current revision's files) to S3 for overnight work."

    def handle(self, *args, **opts):
        store = store_from_env()
        for p in Project.objects.exclude(head_revision=None):
            write_manifest(store, p.slug, p.head_revision, files_at(p))
            self.stdout.write(f"{p.slug}: revision {p.head_revision}")
