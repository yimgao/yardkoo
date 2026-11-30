"""Delete sidework evidence photos past the retention window.

Reference images attached to task templates are kept. Deterministic and
idempotent; schedule it externally (cron/launchd) — there is no background
worker in this app.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from schedule.models import Audit, Photo


class Command(BaseCommand):
    help = "Delete sidework evidence photos older than the retention window; reference images are kept."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=None,
                            help="Override the configured retention window.")

    def handle(self, *args, **options):
        days = options.get("days") if options.get("days") is not None else settings.SIDEWORK_PHOTO_RETENTION_DAYS
        if days <= 0:
            self.stdout.write("Retention is disabled (days <= 0); nothing purged.")
            return
        cutoff = timezone.now() - timedelta(days=days)
        stale = list(Photo.objects.filter(kind="evidence", created_at__lt=cutoff))
        paths = [photo.file.name for photo in stale]
        with transaction.atomic():
            # Rows and audit commit first; files are only touched after the
            # commit so a rollback never leaves records pointing at nothing.
            for photo in stale:
                photo.delete()
            if stale:
                Audit.objects.create(actor=None, role="System", action="photo_purge", object="photos",
                                     result="purged", details={"days": days, "count": len(stale)})
            transaction.on_commit(lambda: [default_storage.delete(name) for name in paths])
        removed = len(stale)
        self.stdout.write(f"Purged {removed} evidence photo(s) older than {days} day(s).")
