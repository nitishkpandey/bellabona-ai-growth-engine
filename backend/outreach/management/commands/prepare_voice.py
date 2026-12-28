import time

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from core.llm.local_model import ModelProblem
from crm.management.commands._shared import find_campaign
from engines.outreach_engine.understanding import understand

EXAMPLE = ("Sind Sie bereit?", "Ja.")


class Command(BaseCommand):
    help = "Load the campaign's local language model before a simulated call."

    def add_arguments(self, parser):
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")

    def handle(self, *args, campaign, **options):
        ai = find_campaign(campaign).as_settings()["ai"]
        # The first request loads the model. The second must be as fast as a turn in a call.
        for step, limit in (("loaded", settings.VOICE["model_load_timeout_s"]), ("ready", None)):
            started = time.monotonic()
            try:
                understand(*EXAMPLE, ai, timeout_s=limit)
            except ModelProblem as problem:
                raise CommandError(
                    f"{problem} Is the local model server running? See the README."
                ) from problem
            self.stdout.write(f"{ai['model']} {step} in {time.monotonic() - started:.1f} s")
