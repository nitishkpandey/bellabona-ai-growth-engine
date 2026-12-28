import json
import os
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from crm.coverage import coverage_warning, same_place
from crm.management.commands._shared import find_campaign
from crm.models import Campaign, DataClass
from engines.lead_engine.discovery import promote_sample
from engines.lead_engine.enrichment import audit_sample, review_csv, sampled, summary
from engines.lead_engine.verification import run_campaign
from integrations.scraping.web import Fetcher, LimitProblem, source_limits


def _write_private(path: Path, text: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
        os.fchmod(descriptor, 0o600)
        handle.write(text)


def read_limits(campaign: Campaign) -> dict:
    try:
        return source_limits(campaign.later_settings)
    except LimitProblem as error:
        raise CommandError(str(error)) from error


class Command(BaseCommand):
    help = "Read the sampled employers' websites, score them and write a private review sheet."

    def add_arguments(self, parser):
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")

    def handle(self, *args, campaign, **options):
        campaign = find_campaign(campaign)
        limits = read_limits(campaign)
        run = campaign.discoveries.exclude(source__has_key="selection").first()
        if not run or not run.sample.get("ids") or not same_place(run.city, campaign.city):
            raise CommandError("No sample for this campaign's city. Use discover first.")
        if len(sampled(run)) != len(run.sample["ids"]):
            raise CommandError("The sampled places belong to a newer run. Use discover again.")
        if warning := coverage_warning(campaign):
            raise CommandError(f"{warning} Then set the campaign's source city and region.")
        promote_sample(run)
        audit_sample(run, Fetcher(limits, settings.VAR_DIR / "cache"))
        scored = run_campaign(campaign, DataClass.RESEARCH)
        folder = settings.VAR_DIR / "pilot"
        folder.mkdir(exist_ok=True, mode=0o700)
        text = json.dumps(summary(run), ensure_ascii=False, indent=2)
        _write_private(folder / "review.csv", review_csv(run, scored))
        _write_private(folder / "summary.json", text + "\n")
        self.stdout.write(text)
        self.stdout.write(f"Review sheet: {folder / 'review.csv'}")
