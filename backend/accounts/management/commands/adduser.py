from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from accounts.models import Membership, Org


class Command(BaseCommand):
    help = "Create (or update) a user and make them owner of an org. Password is read from DOLLY_PASSWORD or prompted."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--org", default="personal")
        parser.add_argument("--superuser", action="store_true")

    def handle(self, username, org, superuser, **opts):
        import getpass, os, sys
        from django.core.management.base import CommandError
        pw = os.environ.get("DOLLY_PASSWORD")
        if not pw:
            if not sys.stdin.isatty():
                raise CommandError("No terminal to ask for a password in. Run this in a Terminal window "
                                   "(not through Claude's ! prefix), or set DOLLY_PASSWORD.")
            pw = getpass.getpass(f"password for {username}: ")
            if pw != getpass.getpass("again: "):
                raise CommandError("Passwords don't match.")
        U = get_user_model()
        u, created = U.objects.get_or_create(username=username)
        u.set_password(pw)
        u.is_staff = u.is_superuser = superuser or u.is_superuser
        u.save()
        o, _ = Org.objects.get_or_create(slug=org, defaults={"name": org.replace("-", " ").title()})
        Membership.objects.update_or_create(user=u, org=o, defaults={"role": Membership.Role.OWNER})
        self.stdout.write(self.style.SUCCESS(f"{'created' if created else 'updated'} {username}, owner of {org}"))
