from django.core.management.base import BaseCommand

from dolly_core.config import store_from_env
from projects.reindex import reindex


class Command(BaseCommand):
    help = "Rebuild the Postgres index from S3 (the source of truth)."

    def add_arguments(self, parser):
        parser.add_argument("projects", nargs="*", help="project ids (default: all)")

    def handle(self, *args, projects=None, **opts):
        stats = reindex(store_from_env(), log=self.stdout.write, project_ids=projects or None)
        self.stdout.write(self.style.SUCCESS(f"indexed {stats}"))
