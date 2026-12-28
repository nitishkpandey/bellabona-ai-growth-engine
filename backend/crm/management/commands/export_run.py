import os

from django.core.management import BaseCommand, CommandError

from crm.models import DataClass
from engines.lead_engine.export import run_to_csv

from ._shared import find_run


class Command(BaseCommand):
    help = "Export a run as a ranked CSV. Default: the latest research run."

    def add_arguments(self, parser):
        parser.add_argument("--run", help="Run ID")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--output", help="File to write. Default: print without contact names.")
        parser.add_argument("--allow-test-data", action="store_true")

    def handle(self, *args, run, campaign, output, allow_test_data, **options):
        found = find_run(run, campaign)
        if found.data_class != DataClass.RESEARCH and not allow_test_data:
            raise CommandError(f"This run holds {found.data_class} data. Add --allow-test-data.")
        text = run_to_csv(found, with_names=bool(output))
        if output:
            # The file holds contact names, so only the owner may read it.
            descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                os.fchmod(descriptor, 0o600)
                handle.write(text)
            self.stdout.write(f"Wrote {found.results.count()} rows to {output}")
        else:
            self.stdout.write(text, ending="")
