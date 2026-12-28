from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError

from creative.models import CreativeVersion
from engines.creative_engine.copywriter import BriefProblem
from engines.creative_engine.export import last_run, output_folder
from engines.creative_engine.feedback import SettingsProblem, load_settings
from engines.creative_engine.report import write_csv
from engines.creative_engine.results import COLUMNS
from engines.creative_engine.simulation import simulate_results
from inbound.models import identifier


class Command(BaseCommand):
    help = "Write invented results for registered ads to a CSV file. Every row is marked."

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, help="Name for this set of numbers.")
        parser.add_argument("--seed", type=int, required=True)
        parser.add_argument("--start", type=date.fromisoformat, required=True)
        parser.add_argument("--end", type=date.fromisoformat, required=True)
        parser.add_argument("--batch", help="Only the ads of this folder below var/creatives.")

    def handle(self, *args, source, seed, start, end, batch, **options):
        try:
            identifier(source)
            rules = load_settings()
            versions = list(CreativeVersion.objects.all())
            if batch:
                wanted = last_run(output_folder(batch))
                versions = [version for version in versions if version.creative_id in wanted]
        except ValidationError as problem:
            raise CommandError(f"--source: {' '.join(problem.messages)}") from problem
        except (BriefProblem, SettingsProblem) as problem:
            raise CommandError(str(problem)) from problem
        if not versions:
            raise CommandError("No registered ads found. Run register_creatives first.")
        folder: Path = settings.VAR_DIR / "experiments"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{source}.csv"
        if path.exists():
            raise CommandError(f"{path} exists and may hold your changes. Choose another --source.")
        write_csv(path, COLUMNS, simulate_results(versions, source, seed, start, end, rules))
        self.stdout.write(f"{len(versions)} simulated results, not imported yet: {path}")
