import datetime as dt
import json
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError, call_command
from django.db import transaction
from django.utils import timezone

from creative.models import CreativeVersion, PerformanceResult
from crm.models import Campaign, CampaignRun, Company, DataClass
from crm.safety import EXAMPLE
from discovery.models import Candidate, DiscoveryRun
from engines.creative_engine.export import output_folder
from engines.creative_engine.feedback import load_settings
from engines.creative_engine.report import write_csv
from engines.creative_engine.results import COLUMNS, import_results
from engines.creative_engine.simulation import simulate_results
from engines.lead_engine import shortlist
from engines.lead_engine.discovery import site_for
from engines.lead_engine.research import import_facts
from inbound.models import Lead
from planning.refresh import refresh

SIMULATED = "simulated-launch"
SEED = 7


class Command(BaseCommand):
    help = (
        "Give a new database what the app needs: the campaign, the launch ads in German and "
        "English with simulated results, and invented example companies if there are no real "
        "ones. Repeatable. It changes no record that is already there."
    )

    def handle(self, *args, **options):
        if not Campaign.objects.exists():
            call_command("import_campaign", stdout=self.stdout)
        campaign = Campaign.objects.order_by("pk").first()
        assert campaign  # noqa: S101 - imported above, for the type checker
        if not (
            Candidate.objects.exists()
            or Company.objects.filter(data_class=DataClass.RESEARCH).exists()
            or CampaignRun.objects.exists()
            or Lead.objects.exists()
        ):
            self._employers(campaign)
        self._ads(campaign)

    @transaction.atomic
    def _employers(self, campaign: Campaign) -> None:
        path = settings.CAMPAIGNS_DIR / "examples.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for place in data["cities"]:
            run = DiscoveryRun.objects.create(
                campaign=campaign,
                city=place["city"],
                region=place["region"],
                radius_km=campaign.radius_km,
                source={"attribution": data["note"], "licence": "none, invented"},
            )
            for employer in place["employers"]:
                assert employer["id"].startswith(EXAMPLE)  # noqa: S101 - it carries the label
                item = Candidate.objects.create(
                    campaign=campaign,
                    search_city=run.city,
                    candidate_id=employer["id"],
                    run=run,
                    name=employer["name"],
                    industry=employer["industry"],
                    office_type="invented example",
                    address=employer["address"],
                    city=run.city,
                    website=f"https://example.com/{employer['id']}",
                    status=Candidate.Status.EMPLOYER,
                )
                facts = shortlist.parse_facts(_rows(employer), {item.candidate_id})
                import_facts(site_for(item), facts[item.candidate_id], Counter())
        try:
            done = refresh(campaign)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        drafts = len(done.batch.drafts) if done.batch else 0
        self.stdout.write(
            f"There is no research yet, so invented example companies are shown, with {drafts} "
            "drafts. Real research comes in with import_research."
        )

    def _ads(self, campaign: Campaign) -> None:
        """Rendered once, then kept in var/creatives."""
        for brief, batch in settings.LAUNCH_ADS.items():
            path = settings.BASE_DIR / "creative" / "briefs" / brief
            first = json.loads(path.read_text(encoding="utf-8"))["stories"][0]["creatives"][0]
            if CreativeVersion.objects.filter(creative_id=first["creative_id"]).exists():
                continue
            drawn = output_folder(batch).exists()
            self.stdout.write(f"Preparing the ads of {path.name}, once. Up to a minute.")
            self.stdout.flush()
            if not drawn:
                self._draw(path, batch, campaign)
            try:
                self._register(batch, campaign)
            except CommandError:
                if not drawn:
                    raise
                # Kept from a campaign with another price or button.
                self._draw(path, batch, campaign)
                self._register(batch, campaign)
        if PerformanceResult.objects.exists() or not CreativeVersion.objects.exists():
            return
        end = timezone.localdate()
        rows = simulate_results(
            list(CreativeVersion.objects.all()),
            SIMULATED,
            SEED,
            end - dt.timedelta(days=13),
            end,
            load_settings(),
        )
        folder = settings.VAR_DIR / "experiments"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{SIMULATED}.csv"
        write_csv(path, COLUMNS, rows)
        new, _ = import_results(path)
        self.stdout.write(f"{new} simulated ad results. No ad was ever published.")

    def _draw(self, path: Path, batch: str, campaign: Campaign) -> None:
        self.stdout.write(f"Drawing the ads of {path.name}. This takes about a minute.")
        self.stdout.flush()
        version = campaign.version
        call_command("make_creatives", str(path), output=batch, campaign=version, stdout=_Quiet())

    def _register(self, batch: str, campaign: Campaign) -> None:
        call_command("register_creatives", batch, campaign=campaign.version, stdout=self.stdout)


class _Quiet:
    """One line for each of 60 ads would hide what matters at the start."""

    def write(self, text: str) -> None: ...

    def flush(self) -> None: ...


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
                "excerpt": f"Invented example: {value}",
                "event_date": "" if days is None else str(today - dt.timedelta(days=days)),
                "reported_on": "",
                "checked_on": str(today),
                "method": "manual",
            }
        )
    return rows
