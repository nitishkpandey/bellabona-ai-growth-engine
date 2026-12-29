from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError
from django.urls import reverse

from crm.management.commands._shared import find_campaign
from engines.outreach_engine.voice import COPIES, create_call, withdraw_unanswered


class Command(BaseCommand):
    help = "Create an invented company with one simulated call. Nobody is called."

    def add_arguments(self, parser):
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--company", default="Acme Office", help="An invented company name.")

        parser.add_argument("--language", choices=COPIES, default="de", help="Of the whole call.")

    def handle(self, *args, campaign, company, language, **options):
        withdraw_unanswered()
        try:
            call = create_call(find_campaign(campaign), company, language)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        self.stdout.write(f"Simulated call {call.pk} for {call.site.company.name}")
        path = reverse("admin:outreach_voicecall_talk", args=[call.pk])
        self.stdout.write(f"Open http://127.0.0.1:8000{path}")
