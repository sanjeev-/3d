"""Propose Dolly's upgrades as Latest versions of each base model (run after deploying the workers)."""
from django.core.management.base import BaseCommand

from projects.models import Project
from production.latest import refresh


class Command(BaseCommand):
    help = "Propose upgrades each base model doesn't have yet (Latest versions to review). Nothing is applied."

    def add_arguments(self, parser):
        parser.add_argument("--project", help="one project's slug (default: all)")

    def handle(self, *args, project=None, **opts):
        qs = Project.objects.filter(slug=project) if project else Project.objects.all()
        for p in qs:
            for r in refresh(p):
                what = "started" if r.get("started") else f"skipped ({r['reason']})" if r.get("reason") else "failed"
                self.stdout.write(f"{p.slug}  {r['target']}  {r['upgrade']} {r['version']}: {what}")
