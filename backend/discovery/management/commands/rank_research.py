import json
import re
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError
from django.utils import timezone

from crm.management.commands._shared import find_campaign
from discovery.management.commands.audit_sample import _write_private
from discovery.management.commands.check_sources import _csv
from discovery.models import ResearchRank
from engines.lead_engine import shortlist
from engines.lead_engine.discovery import candidates_of
from engines.lead_engine.research import save_research
from engines.lead_engine.shortlist import CRITERIA
from engines.lead_engine.signals import signal_age_limits


def _as_text(fact: dict) -> dict:
    """A checked fact as it stood in the table."""
    text = {k: v for k, v in fact.items() if k not in ("published", "latest", "low", "high", "km")}
    text["event_date"] = fact.get("published", fact["event_date"])
    return {k: "" if v is None else str(v) for k, v in text.items()}


class Command(BaseCommand):
    help = "Order researched employers by documented evidence. Without --save nothing changes."

    def add_arguments(self, parser):
        parser.add_argument("facts", help="CSV with one sourced fact per row.")
        parser.add_argument("--folder", required=True, help="New folder below var/.")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--criteria", default=str(CRITERIA), help="JSON with points.")
        parser.add_argument("--as-of", type=date.fromisoformat, help="Day that decides freshness.")
        parser.add_argument(
            "--save",
            action="store_true",
            help="Import the facts as unverified evidence and keep the order with a new run.",
        )
        parser.add_argument(
            "--signals", help="Findings file of check_sources. Its current signals are added."
        )
        parser.add_argument("--top", type=int, default=10)
        parser.add_argument("--rejections", type=int, default=5)

    def handle(
        self,
        facts,
        *args,
        folder,
        campaign,
        criteria,
        as_of,
        save,
        signals,
        top,
        rejections,
        **options,
    ):
        campaign = find_campaign(campaign)
        if not re.fullmatch(r"[a-z0-9_-]+", folder):
            raise CommandError("Use lower case letters, digits, - and _ for the folder.")
        folder = settings.VAR_DIR / folder
        if folder.exists():
            raise CommandError("This folder already exists. Choose another one.")
        known = {c.candidate_id for c in candidates_of(campaign)}
        today = as_of or timezone.localdate()
        try:
            criteria = json.loads(Path(criteria).read_text(encoding="utf-8"))
            if not isinstance(criteria, dict):
                raise ValueError("the file must contain named settings")
            found = shortlist.read_facts(Path(facts), known)
            left_out = []
            if signals:
                limits = signal_age_limits(campaign.as_settings())
                merged, left_out = shortlist.join_signals(
                    [fact for facts_of_site in found.values() for fact in facts_of_site],
                    shortlist.read_findings(Path(signals)),
                    known,
                    limits,
                    today,
                )
                found = shortlist.parse_facts([_as_text(fact) for fact in merged], known)
            rows = shortlist.build_shortlist(campaign, found, criteria, today)
            saved = save_research(campaign, found, rows, today) if save else None
        except shortlist.FactProblem as error:
            raise CommandError(str(error)) from error
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        except (OSError, ValueError, KeyError) as error:
            raise CommandError(f"The criteria cannot be used: {error!r}") from error
        report = shortlist.summary(campaign, rows, top, rejections)
        folder.mkdir(parents=True, mode=0o700)
        _write_private(folder / "research_ranking.csv", _csv(shortlist.table(rows)))
        for group in ("ready", "incomplete", "review", "rejected"):
            chosen = [r for r in rows if r["group"] == group]
            _write_private(folder / f"{group}.csv", _csv(shortlist.table(chosen)))
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        _write_private(folder / "summary.json", text)
        groups = ", ".join(f"{name} {count}" for name, count in report["groups"].items())
        self.stdout.write(f"Candidates: {report['candidates']} ({groups})")
        for reason in left_out:
            self.stdout.write(f"Signal left out: {reason}")
        if saved and saved.changed:
            names = ", ".join(saved.changed)
            self.stdout.write(f"Official result changed by a contradicting fact: {names}")
        else:
            self.stdout.write("Research order only. Official scores are unchanged.")
        if saved:
            self.stdout.write(f"Run {saved.run.pk} keeps the {ResearchRank.LABEL}.")
            self.stdout.write(f"New evidence records, all unverified: {saved.new_evidence}")
            if saved.not_imported:
                left = ", ".join(f"{k} {n}" for k, n in sorted(saved.not_imported.items()))
                self.stdout.write(
                    f"Not imported: {left}. The CRM has no field for them, or a person corrected "
                    "or erased the contact."
                )
