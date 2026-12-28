from pathlib import Path

from django.core.management import BaseCommand, CommandError

from engines.creative_engine.results import ResultProblem, import_results


class Command(BaseCommand):
    help = "Import ad results from a CSV file. Stored results are never changed."

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument("--source", help="Store the rows under this name, not the one inside.")

    def handle(self, *args, file, source, **options):
        try:
            new, same = import_results(file, source)
        except ResultProblem as problem:
            raise CommandError(str(problem)) from problem
        self.stdout.write(f"{new} results imported, {same} already stored.")
