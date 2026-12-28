import csv
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from crm.importers import ImportProblem, import_sites


class Command(BaseCommand):
    help = "Import researched sites from CSV. Safe to repeat; nothing is duplicated."

    def add_arguments(self, parser):
        # The private research table stays outside Git and apart from the public campaign inputs.
        private = settings.BASE_DIR.parent / "foundation" / "sites.csv"
        parser.add_argument("path", nargs="?", default=private)
        parser.add_argument("--update", action="store_true", help="Accept changed file values.")
        parser.add_argument(
            "--search-city",
            help="Campaign city these sites were researched for. Default: each row's own city.",
        )

    def handle(self, *args, path, update, search_city, **options):
        try:
            self.stdout.write(import_sites(Path(path), search_city, update))
        except (ImportProblem, OSError, ValueError, csv.Error) as error:
            raise CommandError(str(error)) from error
