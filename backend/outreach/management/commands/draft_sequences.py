import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError

from crm.management.commands._shared import find_run, refuse_working_database
from discovery.management.commands.audit_sample import _write_private
from discovery.models import ResearchRank
from engines.outreach_engine.sequences import Batch, create_sequences, sequences_to_csv


def _estimate_notes(batch: Batch) -> list[str]:
    if not batch.estimated:
        return []
    kinds = ", ".join(f"{kind} {n}" for kind, n in sorted(batch.other_contact.items()))
    persona = f"no known contact for {batch.persona}"
    return [
        f"Order: {ResearchRank.LABEL}",
        f"Left out, research incomplete: {batch.incomplete}",
        f"Left out, not in the research order: {batch.unresearched}",
        f"Left out, {persona}: {batch.other_contact.total()}" + (f" ({kinds})" if kinds else ""),
    ]


def _report(batch: Batch) -> list[str]:
    lines = [
        f"Employers with a full sequence: {len(batch.sequences)} of {batch.wanted}",
        f"Shortfall: {batch.shortfall}",
        f"Drafts: {len(batch.drafts)}. New drafts: {batch.new_drafts}",
        f"Qualified leads among them: {sum(s.result.qualified for s in batch.sequences)}",
        f"Left out, still unverified: {batch.unverified}",
        f"Left out, excluded: {batch.excluded}",
        f"Left out, same employer: {batch.duplicates}",
        *_estimate_notes(batch),
        *(f"Left out, {problem}" for problem in batch.problems),
        "Written from fixed templates. No AI model was used. Nothing was sent.",
    ]
    if batch.tied:
        lines.append(
            f"{batch.tied} more companies have the same estimate as the last one chosen. "
            "Equals are ordered by identifier, not by merit."
        )
    if any(s.result.eligibility != "eligible" for s in batch.sequences):
        lines.insert(0, "PREVIEW: these employers are unverified. This is not a top ten.")
    return lines


class Command(BaseCommand):
    help = "Draft email and LinkedIn sequences for review from a saved run. Nothing is sent."

    def add_arguments(self, parser):
        parser.add_argument("--run", help="Run ID. Default: the latest research run.")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--limit", type=int, default=10, help="Number of employers.")
        parser.add_argument("--folder", required=True, help="New folder below var/.")
        parser.add_argument(
            "--include-unverified",
            action="store_true",
            help="Internal preview with unverified companies. Needs a separate database.",
        )

    def handle(self, *args, run, campaign, limit, folder, include_unverified, **options):
        if limit < 1:
            raise CommandError("The limit must be at least 1.")
        if not re.fullmatch(r"[a-z0-9_-]+", folder) or (settings.VAR_DIR / folder).exists():
            raise CommandError("Name a new folder: lower case letters, digits, - and _.")
        if include_unverified:
            refuse_working_database()
        try:
            batch = create_sequences(find_run(run, campaign), limit, include_unverified)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        folder = settings.VAR_DIR / folder
        folder.mkdir(mode=0o700)
        _write_private(folder / "sequences.csv", sequences_to_csv(batch.sequences))
        report = "\n".join(_report(batch))
        _write_private(folder / "summary.txt", report + "\n")
        self.stdout.write(report)
        self.stdout.write(f"Private export: {folder / 'sequences.csv'}")
