import datetime as dt
import json
from collections import Counter

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError, call_command
from django.db import transaction
from django.utils import timezone

from creative.models import CreativeVersion, PerformanceResult
from crm.management.commands._shared import find_campaign, refuse_working_database
from crm.models import Campaign, Site
from discovery.models import Candidate, DiscoveryRun
from engines.creative_engine.feedback import load_settings
from engines.creative_engine.report import write_csv
from engines.creative_engine.results import COLUMNS, import_results
from engines.creative_engine.simulation import simulate_results
from engines.lead_engine import shortlist
from engines.lead_engine.discovery import site_for
from engines.lead_engine.research import import_facts
from inbound.models import Lead
from planning.refresh import refresh

BRIEF = settings.BASE_DIR / "creative" / "briefs" / "demo.json"


class Command(BaseCommand):
    help = "Fill a separate database with invented employers, ads and results. Repeatable."

    def handle(self, *args, **options):
        refuse_working_database()
        data = json.loads((settings.CAMPAIGNS_DIR / "demo.json").read_text(encoding="utf-8"))
        if demo := Candidate.objects.filter(candidate_id__startswith="demo-").first():
            self.stdout.write("The demo employers are already there and stay as they are.")
            campaign = demo.campaign
        else:
            research = Site.objects.filter(data_class="research")
            if any(
                rows.exists() for rows in (research, Candidate.objects.all(), Lead.objects.all())
            ):
                raise CommandError(
                    "This database holds other records. Use an empty one for the demo."
                )
            if not Campaign.objects.exists():
                call_command("import_campaign", stdout=self.stdout)
            campaign = find_campaign(None)
            self._employers(campaign, data)
        self._ads(campaign, data["ads"])

    @transaction.atomic
    def _employers(self, campaign: Campaign, data: dict) -> None:
        for place in data["cities"]:
            run = DiscoveryRun.objects.create(
                campaign=campaign,
                city=place["city"],
                region=place["region"],
                radius_km=campaign.radius_km,
                source={"attribution": data["note"], "licence": "none, invented"},
            )
            for employer in place["employers"]:
                item = Candidate.objects.create(
                    campaign=campaign,
                    search_city=run.city,
                    candidate_id=employer["id"],
                    run=run,
                    name=employer["name"],
                    industry=employer["industry"],
                    office_type="invented for the demo",
                    address=employer["address"],
                    city=run.city,
                    website=f"https://example.com/{employer['id']}",
                    status=Candidate.Status.EMPLOYER,
                )
                facts = shortlist.parse_facts(_rows(employer), {item.candidate_id})
                import_facts(site_for(item), facts[item.candidate_id], Counter())
        try:
            done = refresh(campaign, previews=True)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        drafts = len(done.batch.drafts) if done.batch else 0
        self.stdout.write(f"Demo run {done.run.pk} with {drafts} drafts. All of it is invented.")

    def _ads(self, campaign: Campaign, ads: dict) -> None:
        if not CreativeVersion.objects.exists():
            version, batch = campaign.version, ads["batch"]
            call_command(
                "make_creatives", str(BRIEF), output=batch, campaign=version, stdout=self.stdout
            )
            call_command("register_creatives", batch, campaign=version, stdout=self.stdout)
        if PerformanceResult.objects.filter(source=ads["source"]).exists():
            return
        end = timezone.localdate()
        rows = simulate_results(
            list(CreativeVersion.objects.all()),
            ads["source"],
            ads["seed"],
            end - dt.timedelta(days=13),
            end,
            load_settings(),
        )
        folder = settings.VAR_DIR / "experiments"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{ads['source']}.csv"
        write_csv(path, COLUMNS, rows)
        new, _ = import_results(path)
        self.stdout.write(f"{new} simulated ad results imported.")


def _rows(employer: dict) -> list[dict]:
    """The facts as rows of the research table, so that they pass the same checks."""
    today = timezone.localdate()
    rows = []
    for fact in employer["facts"]:
        value = fact.get("value", employer["address"])
        days = fact.get("event_days_ago")
        rows.append(
            {
                "site_id": employer["id"],
                "field": fact["field"],
                "value": value,
                "person": fact.get("person", ""),
                "scope": "site",
                "source_url": f"https://example.com/{employer['id']}/{fact['field']}",
                "excerpt": f"Invented for the demo: {value}",
                "event_date": "" if days is None else str(today - dt.timedelta(days=days)),
                "reported_on": "",
                "checked_on": str(today),
                "method": "manual",
            }
        )
    return rows
