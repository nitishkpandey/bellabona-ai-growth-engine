import json
import re
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError
from django.utils import timezone

from crm.management.commands._shared import find_campaign
from discovery import shortlist
from discovery.management.commands.audit_sample import _write_private
from discovery.management.commands.check_sources import _csv
from discovery.models import Candidate

CRITERIA = Path(shortlist.__file__).parent / "research_ranking.json"


class Command(BaseCommand):
    help = "Order researched employers by documented evidence. Reads the CRM and changes nothing."

    def add_arguments(self, parser):
        parser.add_argument("facts", help="CSV with one sourced fact per row.")
        parser.add_argument("--folder", required=True, help="New folder below var/.")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--criteria", default=str(CRITERIA), help="JSON with points.")
        parser.add_argument("--as-of", type=date.fromisoformat, help="Day that decides freshness.")
        parser.add_argument("--top", type=int, default=10)
        parser.add_argument("--rejections", type=int, default=5)

    def handle(self, facts, *args, folder, campaign, criteria, as_of, top, rejections, **options):
        campaign = find_campaign(campaign)
        if not re.fullmatch(r"[a-z0-9_-]+", folder):
            raise CommandError("Use lower case letters, digits, - and _ for the folder.")
        folder = settings.VAR_DIR / folder
        if folder.exists():
            raise CommandError("This folder already exists. Choose another one.")
        known = Candidate.objects.filter(run__campaign=campaign).values_list(
            "candidate_id", flat=True
        )
        today = as_of or timezone.localdate()
        try:
            criteria = json.loads(Path(criteria).read_text(encoding="utf-8"))
            found = shortlist.read_facts(Path(facts), set(known))
            rows = shortlist.build_shortlist(campaign, found, criteria, today)
        except shortlist.FactProblem as error:
            raise CommandError(str(error)) from error
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        except (OSError, ValueError, KeyError) as error:
            raise CommandError(f"The criteria cannot be used: {error!r}") from error
        report = shortlist.summary(campaign, rows, top, rejections)
        folder.mkdir(parents=True, mode=0o700)
        _write_private(folder / "research_ranking.csv", _csv(rows))
        for group in ("ready", "incomplete", "review", "rejected"):
            chosen = [r for r in rows if r["group"] == group]
            _write_private(folder / f"{group}.csv", _csv(chosen))
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        _write_private(folder / "summary.json", text)
        groups = ", ".join(f"{name} {count}" for name, count in report["groups"].items())
        self.stdout.write(f"Candidates: {report['candidates']} ({groups})")
        self.stdout.write("Research order only. Official scores are unchanged.")
