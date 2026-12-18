from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from pathlib import Path

from accounts.models import Org
from dolly_core import importer
from dolly_core.config import store_from_env
from projects.models import Project
from projects.revisions import commit

REPO = Path(settings.BASE_DIR).parent


class Command(BaseCommand):
    help = "Import a legacy projects/<name> folder: stage + verify, upload blobs to S3, record revision 1."

    def add_arguments(self, parser):
        parser.add_argument("project")
        parser.add_argument("--org", default="personal")
        parser.add_argument("--title", default=None)
        parser.add_argument("--projects-dir", default=str(REPO / "projects"))

    def handle(self, project, org, title, projects_dir, **opts):
        if Project.objects.filter(slug=project).exists():
            raise CommandError(f"{project} already exists in Dolly")
        src = Path(projects_dir) / project
        if not src.is_dir():
            raise CommandError(f"no such project folder: {src}")
        staging = REPO / "scratch/dolly_import" / project
        rep = importer.stage(src, Path(projects_dir) / "common", staging, log=self.stdout.write)
        self.stdout.write(rep.summary())
        store = store_from_env()
        files = importer.upload(store, staging, rep, log=self.stdout.write)
        o, _ = Org.objects.get_or_create(slug=org, defaults={"name": org.replace("-", " ").title()})
        p = Project.objects.create(slug=project, org=o, title=title or importer.project_title(staging, project))
        rev = commit(p, files, f"Import from projects/{project}", author="dolly import", expected_parent=None,
                     meta={"import": {k: v for k, v in rep.__dict__.items() if k != "verify"}}, store=store)
        self.stdout.write(self.style.SUCCESS(f"{project}: revision {rev.number}, {rev.file_count} files"))
