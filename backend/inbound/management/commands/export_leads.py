from django.core.management import BaseCommand

from inbound.transfer import leads_as_csv, leads_as_lines


class Command(BaseCommand):
    help = "Print all leads for import_leads, or with --csv for a spreadsheet. Personal data."

    def add_arguments(self, parser):
        parser.add_argument("--csv", action="store_true")

    def handle(self, *args, csv, **options):
        self.stdout.write(leads_as_csv() if csv else leads_as_lines(), ending="")
