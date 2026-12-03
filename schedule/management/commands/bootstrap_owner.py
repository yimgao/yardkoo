"""Create the first Owner account on a fresh production database.

The web UI's account management needs a signed-in manager or owner, so the
initial owner is bootstrapped from the command line. The password is prompted
for and never logged; the creation is audited as a system action.
"""
import getpass
import sys

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from schedule import accounts as accounts_policy
from schedule.models import Account, Audit


class Command(BaseCommand):
    help = "Create the first Owner account; prompts for a password twice."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--first-name", dest="first_name", required=True)
        parser.add_argument("--last-name", dest="last_name", required=True)
        parser.add_argument("--password-stdin", action="store_true",
                            help="Read one password line from stdin instead of prompting.")

    def handle(self, *args, **options):
        username = options["username"]
        if not accounts_policy.USERNAME.fullmatch(username or ""):
            raise CommandError("username: use 3-30 letters, numbers, dots, dashes or underscores")
        if Account.objects.filter(username__iexact=username).exists():
            raise CommandError(f"username {username!r} is already in use")
        if options["password_stdin"]:
            password = sys.stdin.readline().rstrip("\n")
        else:
            password = getpass.getpass("Password (min 10 characters): ")
            if password != getpass.getpass("Password (again): "):
                raise CommandError("passwords do not match")
        try:
            accounts_policy._password(password)
        except Exception:
            raise CommandError("password: use at least 10 characters")
        try:
            with transaction.atomic():
                owner = Account(username=username, first_name=options["first_name"],
                                last_name=options["last_name"], role="Owner")
                owner.set_password(password)
                owner.save()
                Audit.objects.create(actor=None, role="System", action="account_create",
                                      object=f"account:{owner.pk}", result="bootstrap",
                                      details={"username": username})
        except IntegrityError:
            raise CommandError(f"username {username!r} is already in use")
        self.stdout.write(self.style.SUCCESS(
            f"Created owner {username}. Sign in at /login/ and add staff from Accounts."))
