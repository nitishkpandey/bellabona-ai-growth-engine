import sys

from django.core.management import BaseCommand, CommandError

from engines.inbound_engine.lead_capture import keep_days, remove_expired
from inbound.transfer import TransferProblem, import_lines


class Command(BaseCommand):
    help = "Read the output of export_leads from standard input. Safe to repeat."

    def handle(self, *args, **options):
        try:
            counts = import_lines(sys.stdin)
            remove_expired(keep_days())
        except TransferProblem as error:
            raise CommandError(str(error)) from error
        self.stdout.write(", ".join(f"{name}: {count}" for name, count in counts.items()))
