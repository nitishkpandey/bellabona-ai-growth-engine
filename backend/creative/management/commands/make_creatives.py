from pathlib import Path

from django.core.management import BaseCommand, CommandError

from crm.management.commands._shared import find_campaign
from crm.models import Company
from engines.creative_engine.copywriter import BriefProblem, read_batch
from engines.creative_engine.export import make_batch
from engines.creative_engine.results import find_changed_ads


class Command(BaseCommand):
    help = "Render the ads of a brief into var/creatives. Nothing is published."

    def add_arguments(self, parser):
        parser.add_argument("brief", type=Path, help="JSON file with one story or a batch.")
        parser.add_argument("--output", required=True, help="Folder name below var/creatives.")
        parser.add_argument(
            "--reuse", help="Copy unchanged ads from this earlier batch, which stays as it is."
        )
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")

    def handle(self, *args, brief, output, campaign, reuse=None, **options):
        settings = find_campaign(campaign).as_settings()
        companies = set(Company.objects.values_list("name", flat=True))
        try:
            _, ads = read_batch(brief, settings["offer"]["cta"])
            if changed := find_changed_ads(ads, settings):
                raise BriefProblem(
                    f"Already registered with other content: {', '.join(changed)}. "
                    "Give a changed ad a new creative_id, so old results stay with the old ad."
                )
            result = make_batch(brief, output, settings, companies, reuse)
        except BriefProblem as problem:
            raise CommandError(str(problem)) from problem
        for ad in result.entries:
            passed = "unchanged, needs review" if ad["reused"] else "needs review"
            state = passed if ad["approved"] else "REJECTED"
            self.stdout.write(f"{ad['creative_id']}: {state} in {ad['seconds']} s")
            for reason in ad["reasons"]:
                self.stdout.write(f"  {reason}")
        approved = sum(ad["approved"] for ad in result.entries)
        total = len(result.entries)
        self.stdout.write(f"{approved} of {total} ads in {result.seconds:.1f} s: {result.folder}")
        if approved < total:
            raise CommandError(f"{total - approved} ads were rejected. See index.html.")
