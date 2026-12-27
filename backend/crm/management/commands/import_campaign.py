from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from crm.importers import ImportProblem, import_campaign


class Command(BaseCommand):
    help = (
        "Import campaign settings. Safe to repeat; admin edits are kept unless --update is given."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", nargs="?", default=settings.FOUNDATION_DIR / "campaign.json")
        parser.add_argument("--update", action="store_true")

    def handle(self, *args, path, update, **options):
        try:
            self.stdout.write(import_campaign(Path(path), update))
        except (ImportProblem, OSError, ValueError) as error:
            raise CommandError(str(error)) from error
