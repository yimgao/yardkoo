from django.core.management.base import BaseCommand
from schedule import prescreen


class Command(BaseCommand):
    help = ("Run the local mock Sidework photo pre-screen over pending submissions. "
            "Safe to run repeatedly; completed and failed tasks are never reprocessed.")

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=200,
                            help="Maximum pending tasks to process in one run (default 200).")

    def handle(self, *args, **options):
        summary = prescreen.process_pending(limit=max(1, options["limit"]))
        self.stdout.write(
            f"pending={summary['pending']} completed={summary['completed']} "
            f"failed={summary['failed']} superseded={summary['superseded']}")
