from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError

from crm.models import CampaignRun, DataClass
from outreach.services import create_email_draft


class Command(BaseCommand):
    help = "Draft one email for review from the latest research run. Nothing is sent."

    def add_arguments(self, parser):
        parser.add_argument("--site", help="Site ID. Default: the top-ranked site.")

    def handle(self, *args, site, **options):
        run = CampaignRun.objects.filter(data_class=DataClass.RESEARCH).first()
        if not run:
            raise CommandError("No research run yet. Use run_scoring first.")
        results = run.results.order_by("rank")
        result = (results.filter(site_ref=site) if site else results).first()
        if not result:
            raise CommandError(f"No result for {site or 'any site'} in the latest run.")
        try:
            draft, created = create_email_draft(result)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        self.stdout.write(f"Draft {draft.pk} {'created' if created else 'already exists'}: {draft}")
        self.stdout.write(f"Status: {draft.get_status_display()}")
        if draft.is_internal_preview:
            self.stdout.write("INTERNAL PREVIEW: this company is not a qualified lead.")
        self.stdout.write(f"\n{draft.subject}\n\n{draft.body}")
