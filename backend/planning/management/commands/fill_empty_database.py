import datetime as dt
import json
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError, call_command
from django.utils import timezone

from creative.models import CreativeVersion, PerformanceResult
from crm.models import Campaign
from engines.creative_engine.copywriter import BriefProblem
from engines.creative_engine.export import correct_gallery, output_folder
from engines.creative_engine.feedback import load_settings
from engines.creative_engine.report import write_csv
from engines.creative_engine.results import COLUMNS, import_results
from engines.creative_engine.simulation import simulate_results

SIMULATED = "simulated-launch"
SEED = 7


class Command(BaseCommand):
    help = (
        "Give a new database what the app needs: the campaign and the launch ads in German and "
        "English, with simulated results. Companies come only from research. Repeatable. It "
        "changes no record that is already there."
    )

    def handle(self, *args, **options):
        if not Campaign.objects.exists():
            call_command("import_campaign", stdout=self.stdout)
        campaign = Campaign.objects.order_by("pk").first()
        assert campaign  # noqa: S101 - imported above, for the type checker
        self._ads(campaign)

    def _ads(self, campaign: Campaign) -> None:
        """Rendered once, then kept in var/creatives."""
        for brief, batch in settings.LAUNCH_ADS.items():
            path = settings.BASE_DIR / "creative" / "briefs" / brief
            first = json.loads(path.read_text(encoding="utf-8"))["stories"][0]["creatives"][0]
            if CreativeVersion.objects.filter(creative_id=first["creative_id"]).exists():
                self._correct(batch, campaign)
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

    def _correct(self, batch: str, campaign: Campaign) -> None:
        """Also for ads that were drawn before their gallery had their language."""
        try:
            if correct_gallery(batch, campaign.offer_cta):
                self.stdout.write(f"The gallery of {batch} is now in the language of its ads.")
        except (BriefProblem, OSError, ValueError, KeyError, TypeError) as problem:
            self.stdout.write(f"The gallery of {batch} stays as it is: {problem}")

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
