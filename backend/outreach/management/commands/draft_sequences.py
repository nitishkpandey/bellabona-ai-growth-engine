import re
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError

from crm.models import CampaignRun, DataClass
from discovery.management.commands.audit_sample import _write_private
from outreach.sequences import Batch, create_sequences, sequences_to_csv


def _find_run(run_id: str | None) -> CampaignRun:
    try:
        runs = CampaignRun.objects.filter(pk=run_id) if run_id else CampaignRun.objects.all()
        run = runs.first() if run_id else runs.filter(data_class=DataClass.RESEARCH).first()
    except ValidationError as error:
        raise CommandError(f"{run_id} is not a run ID.") from error
    if not run:
        raise CommandError("No research run found. Use run_scoring first.")
    return run


def _report(batch: Batch) -> list[str]:
    lines = [
        f"Employers with a full sequence: {len(batch.sequences)} of {batch.wanted}",
        f"Shortfall: {batch.shortfall}",
        f"Drafts: {len(batch.drafts)}. New drafts: {batch.new_drafts}",
        f"Qualified leads among them: {sum(s.result.qualified for s in batch.sequences)}",
        f"Left out, still unverified: {batch.unverified}",
        f"Left out, excluded: {batch.excluded}",
        f"Left out, same employer: {batch.duplicates}",
        *(f"Left out, {problem}" for problem in batch.problems),
        "Written from fixed templates. No AI model was used. Nothing was sent.",
    ]
    if any(s.result.eligibility != "eligible" for s in batch.sequences):
        lines.insert(0, "PREVIEW: these employers are unverified. This is not a top ten.")
    return lines


class Command(BaseCommand):
    help = "Draft email and LinkedIn sequences for review from a saved run. Nothing is sent."

    def add_arguments(self, parser):
        parser.add_argument("--run", help="Run ID. Default: the latest research run.")
        parser.add_argument("--limit", type=int, default=10, help="Number of employers.")
        parser.add_argument("--folder", required=True, help="New folder below var/.")
        parser.add_argument(
            "--include-unverified",
            action="store_true",
            help="Internal preview with unverified companies. Needs a separate database.",
        )

    def handle(self, *args, run, limit, folder, include_unverified, **options):
        if limit < 1:
            raise CommandError("The limit must be at least 1.")
        if not re.fullmatch(r"[a-z0-9_-]+", folder) or (settings.VAR_DIR / folder).exists():
            raise CommandError("Name a new folder: lower case letters, digits, - and _.")
        database = Path(settings.DATABASES["default"]["NAME"]).resolve()
        if include_unverified and database == (settings.VAR_DIR / "crm.sqlite3").resolve():
            raise CommandError("Set BACKEND_DB to a separate database for a preview.")
        try:
            batch = create_sequences(_find_run(run), limit, include_unverified)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        folder = settings.VAR_DIR / folder
        folder.mkdir(mode=0o700)
        _write_private(folder / "sequences.csv", sequences_to_csv(batch.sequences))
        report = "\n".join(_report(batch))
        _write_private(folder / "summary.txt", report + "\n")
        self.stdout.write(report)
        self.stdout.write(f"Private export: {folder / 'sequences.csv'}")
