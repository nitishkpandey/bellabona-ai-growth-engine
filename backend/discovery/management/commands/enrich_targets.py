import csv
import io
import json
import re
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from crm.management.commands._shared import find_campaign
from crm.models import DataClass, Evidence
from discovery.management.commands.audit_sample import _write_private, read_limits
from engines.lead_engine.enrichment import audit_sample, review_csv, sampled, summary
from engines.lead_engine.export import safe_cell
from engines.lead_engine.headcount import precision
from engines.lead_engine.targets import TargetProblem, import_targets, read_targets
from engines.lead_engine.verification import run_campaign
from integrations.scraping.web import Fetcher
from integrations.search.openstreetmap import SourceProblem, region_slug


def _evidence(run) -> list[dict]:
    """Findings without names of people. Names are only in the review sheet."""
    ids = [item.candidate_id for item in sampled(run)]
    rows = Evidence.objects.filter(site__data_class=DataClass.RESEARCH, site__site_id__in=ids)
    return [
        {
            "site_id": e.site.site_id,
            "company": e.site.company.name,
            "field": e.field,
            "value": e.value,
            "minimum_only": e.field == "site_staff"
            and precision(e.excerpt, int(e.value)) == "at least",
            "precision": precision(e.excerpt, int(e.value)) if e.field == "site_staff" else "",
            "scope": e.scope,
            "confidence": e.confidence,
            "source_url": e.source_url,
            "excerpt": e.excerpt,
            "event_date": str(e.event_date or ""),
            "checked_on": str(e.checked_on),
        }
        for e in rows.select_related("site__company")
    ]


def _csv(rows: list[dict]) -> str:
    fields = ["site_id", "company", "value", "scope", "event_date", "excerpt", "source_url"]
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=[*fields, "checked_on"], extrasaction="ignore")
    writer.writeheader()
    writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in rows)
    return "\ufeff" + out.getvalue()


class Command(BaseCommand):
    help = "Read the websites of a hand-selected list of employers and write private results."

    def add_arguments(self, parser):
        parser.add_argument("targets", help="CSV with one row per employer.")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--extract", help="Map extract. Default: the campaign region's.")
        parser.add_argument("--folder", default="pilot_2b", help="Folder below var/.")
        parser.add_argument("--extra-pages", type=int, default=7, choices=range(16))

    def handle(self, targets, *args, campaign, extract, folder, extra_pages, **options):
        campaign = find_campaign(campaign)
        limits = read_limits(campaign)
        if not re.fullmatch(r"[a-z0-9_-]+", folder) or folder in ("pilot", "sources", "cache"):
            raise CommandError("Choose another folder name, in lower case and not in use.")
        folder = settings.VAR_DIR / folder
        default = settings.VAR_DIR / "sources" / f"{region_slug(campaign.region)}.osm.pbf"
        try:
            run = import_targets(
                campaign, read_targets(Path(targets)), Path(extract) if extract else default
            )
        except (TargetProblem, SourceProblem) as error:
            raise CommandError(str(error)) from error
        folder.mkdir(exist_ok=True, mode=0o700)
        audit_sample(run, Fetcher(limits, folder / "cache"), extra_pages=extra_pages)
        scored = run_campaign(campaign, DataClass.RESEARCH)
        evidence = _evidence(run)
        text = json.dumps(summary(run), ensure_ascii=False, indent=2)
        _write_private(folder / "enriched_employers.csv", review_csv(run, scored))
        _write_private(
            folder / "evidence.json", json.dumps(evidence, ensure_ascii=False, indent=1) + "\n"
        )
        _write_private(
            folder / "signals.csv", _csv([e for e in evidence if e["field"] == "signal"])
        )
        _write_private(folder / "summary.json", text + "\n")
        self.stdout.write(text)
        self.stdout.write(f"Private results: {folder}")
