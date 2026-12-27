from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from crm.importers import ImportProblem, import_development

from ._shared import find_campaign


class Command(BaseCommand):
    help = "Import synthetic test rows, kept apart from researched companies."

    def add_arguments(self, parser):
        parser.add_argument("path", nargs="?", default=settings.FOUNDATION_DIR / "development.json")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")

    def handle(self, *args, path, campaign, **options):
        try:
            self.stdout.write(import_development(Path(path), find_campaign(campaign)))
        except KeyError as error:
            raise CommandError(f"Missing field: {error}") from error
        except (ImportProblem, OSError, ValueError) as error:
            raise CommandError(str(error)) from error
