from django.core.management import BaseCommand

from engines.inbound_engine.lead_capture import keep_days, remove_expired


class Command(BaseCommand):
    help = "Delete the leads, with their tasks, that are past their time. Run it daily."

    def handle(self, *args, **options):
        self.stdout.write(f"Removed {remove_expired(keep_days())} expired leads.")
