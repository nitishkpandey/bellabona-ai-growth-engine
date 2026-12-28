import csv
import io
import re
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from crm.management.commands._shared import find_campaign
from discovery.management.commands.audit_sample import _write_private, read_limits
from engines.lead_engine.export import safe_cell
from engines.lead_engine.sources import SourceListProblem, check_sources, read_sources
from integrations.scraping.web import Fetcher


def _csv(rows: list[dict]) -> str:
    out = io.StringIO(newline="")
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in rows)
    return "\ufeff" + out.getvalue()


class Command(BaseCommand):
    help = "Read a list of chosen pages about imported employers. Results go to private files."

    def add_arguments(self, parser):
        parser.add_argument("sources", help="CSV with one row per page.")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--folder", required=True, help="Folder below var/.")

    def handle(self, sources, *args, campaign, folder, **options):
        campaign = find_campaign(campaign)
        if not re.fullmatch(r"[a-z0-9_-]+", folder):
            raise CommandError("Use lower case letters, digits, - and _ for the folder.")
        limits = read_limits(campaign)
        folder = settings.VAR_DIR / folder
        targets = [folder / "direct_pages.csv", folder / "direct_findings.csv"]
        if any(target.exists() for target in targets):
            raise CommandError("This folder already has results. Choose another one.")
        folder.mkdir(exist_ok=True, mode=0o700)
        source = Path(sources)
        fetcher = Fetcher(limits, folder / "cache")
        try:
            rows = read_sources(source)
            results = check_sources(rows, fetcher, source.parent, campaign.as_settings())
        except SourceListProblem as error:
            raise CommandError(str(error)) from error
        for target, rows in zip(targets, results, strict=True):
            _write_private(target, _csv(rows))
        read = sum(page["outcome"] == "read" for page in results[0])
        self.stdout.write(f"Pages read: {read} of {len(results[0])}. Findings: {len(results[1])}.")
