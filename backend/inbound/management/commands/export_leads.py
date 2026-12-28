from django.conf import settings
from django.core.management import BaseCommand, CommandError

from inbound.transfer import leads_as_csv, leads_as_lines


class Command(BaseCommand):
    help = "Print all leads for import_leads, or with --csv for a spreadsheet. Personal data."

    def add_arguments(self, parser):
        parser.add_argument("--csv", action="store_true")

    def handle(self, *args, csv, **options):
        if self.stdout.isatty():
            raise CommandError("This is personal data. Send it to a file or to import_leads.")
        if csv and settings.HOSTING:
            raise CommandError("Make the spreadsheet in your own CRM, not on the public server.")
        self.stdout.write(leads_as_csv() if csv else leads_as_lines(), ending="")
