from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from crm.management.commands._shared import find_campaign
from engines.lead_engine.discovery import choose_sample, discover
from integrations.search.openstreetmap import SourceProblem, fetch_extract


class Command(BaseCommand):
    help = "Find employers for the campaign's city in its regional OpenStreetMap extract."

    def add_arguments(self, parser):
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--file", help="Use this extract instead of the regional download.")
        parser.add_argument("--sample", type=int, default=20)
        parser.add_argument("--seed", type=int, default=20261227)

    def handle(self, *args, campaign, file, sample, seed, **options):
        campaign = find_campaign(campaign)
        try:
            path = (
                Path(file)
                if file
                else fetch_extract(campaign.regional_extract, settings.VAR_DIR / "sources")
            )
            run = discover(campaign, path)
        except (SourceProblem, OSError) as error:
            raise CommandError(str(error)) from error
        source = run.source
        self.stdout.write(f"{run}: {source['provider']}, data {source['data_date']}")
        self.stdout.write(f"{source['attribution']}, {source['licence']}")
        if run.coverage_warning:
            self.stdout.write(f"WARNING: {run.coverage_warning}")
            return
        for name, value in run.counts["by_status"].items():
            self.stdout.write(f"  {name:<14}{value:>6}")
        for name in ("unnamed", "raw_rows"):
            self.stdout.write(f"  {name:<14}{run.counts[name]:>6}")
        for label, name in (
            ("distinct local sites", "distinct_sites"),
            ("distinct local employers", "distinct_employers"),
            ("sites with a website", "with_website"),
        ):
            self.stdout.write(f"{label}: {run.counts[name]}")
        ids = choose_sample(run, size=sample, seed=seed)
        self.stdout.write(
            f"Sample: {len(ids)} of {run.sample['population']} target employers, seed {seed}, "
            f"shortfall {run.sample['shortfall']}"
        )
