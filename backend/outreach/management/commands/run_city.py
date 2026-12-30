import json
import logging
import re
import time
from collections import Counter
from copy import copy as copy_of
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from crm.coverage import coverage_warning, mapped_cities, same_place, use_map_of
from crm.forms import AREA
from crm.management.commands._shared import find_campaign
from discovery.management.commands.audit_sample import _write_private, read_limits
from discovery.management.commands.check_sources import _csv
from discovery.models import Candidate, DiscoveryRun, ResearchRank
from engines.lead_engine import shortlist
from engines.lead_engine.deduplication import split_name
from engines.lead_engine.discovery import (
    candidates_of,
    discover,
    existing_site,
    extend_sample,
    last_read,
    promote_sample,
    research_queue,
)
from engines.lead_engine.enrichment import audit_sample, sampled
from engines.lead_engine.research import facts_on_file, refuse_changed, save_research
from engines.lead_engine.signals import signal_age_limits
from engines.lead_engine.targets import TargetProblem, import_targets, read_targets
from engines.outreach_engine.personalisation import load_copy
from engines.outreach_engine.sequences import (
    COPY,
    Batch,
    choose_steps,
    create_sequences,
    sequences_to_csv,
)
from integrations.scraping.web import Fetcher
from integrations.search.openstreetmap import SourceProblem, fetch_extract

logger = logging.getLogger(__name__)
STEP = 15  # Companies read before checking whether enough are ready.


def _usable(campaign, rows: list[dict]) -> int:
    """Different employers that can get a draft. An agency's advertisement is no employer."""
    ids = [r["site_id"] for r in rows if r["group"] == "ready" and r["persona_contact"] == "yes"]
    items = [i for i in candidates_of(campaign) if i.candidate_id in ids]
    sites = [site for i in items if (site := existing_site(i)) and not site.agency_listing]
    return len({split_name(site.company.name)[0] for site in sites})


def _gaps(rows: list[dict], sample: list[str]) -> dict[str, int]:
    """What the researched companies still lack, most frequent first."""
    missing = Counter(
        gap
        for row in rows
        if row["site_id"] in sample and row["group"] != "rejected"
        for gap in [*row["missing"].split("; "), *row["problems"].split("; ")]
        if gap
    )
    return dict(missing.most_common())


def _report(run: DiscoveryRun, rows: list[dict], batch: Batch, refused: list[str]) -> dict:
    """Counts only, without names of people."""
    items = sampled(run)
    ids = [item.candidate_id for item in items]
    chosen = [row for row in rows if row["site_id"] in ids]
    return {
        "city": run.city,
        "candidates_on_the_map": len(rows),
        "companies_researched": len(items),
        "websites": dict(Counter(item.audit.get("website") for item in items)),
        "groups": dict(sorted(Counter(row["group"] for row in chosen).items())),
        "gaps": _gaps(rows, ids),
        "no_known_contact_for_persona": batch.to_role,
        "drafts": {
            "wanted": batch.wanted,
            "employers": len(batch.sequences),
            "shortfall": batch.shortfall,
            "messages": len(batch.drafts),
        },
        "tied_with_the_last_one_chosen": batch.tied,
        "problems": batch.problems,
        "facts_not_used": refused,
        "qualified_leads": sum(s.result.qualified for s in batch.sequences),
    }


def _move(campaign, city: str) -> None:
    """The campaign in another city, with the region and the map that belong to it."""
    table = mapped_cities()
    name = next((name for name in table if same_place(name, city)), None)
    if not name:
        known = ", ".join(table)
        raise CommandError(f"{city} is not in campaigns/cities.json. There are: {known}.")
    use_map_of(campaign, name)
    campaign.city = campaign.source_city = name
    campaign.region = campaign.source_region = table[name]["region"]


def _new_folder() -> str:
    """So that a schedule can repeat the same command."""
    name, number = f"city-{timezone.localtime():%Y-%m-%d-%H%M%S}", 1
    while (settings.VAR_DIR / (free := name if number == 1 else f"{name}_{number}")).exists():
        number += 1
    return free


def _log_step(run: DiscoveryRun, ids: list[str], step: str) -> None:
    """The places by a number, because a company can bear a person's name."""
    found = {i.candidate_id: i.audit.get("website") for i in sampled(run)}
    outcomes = {
        place if place.startswith("osm-") else f"hand-picked company {number}": found[place]
        for number, place in enumerate(ids, 1)
        if place in found
    }
    for place, outcome in outcomes.items():
        if outcome != "read":
            logger.warning("Not read: %s: %s", place, outcome)
    read = sum(outcome == "read" for outcome in outcomes.values())
    logger.info("%s: %s of %s websites read", step, read, len(outcomes))


class Command(BaseCommand):
    help = (
        "One run for the campaign's city: find employers, read their websites, rank them, draft "
        "previews and report the gaps. Nothing is sent, and everything stays unverified."
    )

    def add_arguments(self, parser):
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument(
            "--folder", help="New folder below var/. Without it, one named after the time."
        )
        parser.add_argument(
            "--city", help="Another city of campaigns/cities.json. The campaign moves there."
        )
        parser.add_argument("--file", help="Use this extract instead of the regional download.")
        parser.add_argument(
            "--companies", help="CSV of hand-picked employers to read instead of the map's."
        )
        parser.add_argument(
            "--sample",
            type=int,
            default=60,
            help="Most companies to research. Reading stops earlier once enough are ready.",
        )
        parser.add_argument("--seed", type=int, default=20261227)
        parser.add_argument(
            "--limit", type=int, default=10, help="Stop reading once so many are ready for drafts."
        )
        parser.add_argument("--extra-pages", type=int, default=7, choices=range(1, 16))

    def handle(self, *args, **options):
        """Log how the run went, so that a run nobody watched can be explained later."""
        self.doing, started = "checking the settings", time.monotonic()
        try:
            self._run(**options)
        except CommandError as error:
            logger.error("City run failed while %s: %s", self.doing, error)
            raise
        except Exception:
            logger.exception("City run failed while %s", self.doing)
            raise
        except KeyboardInterrupt:
            logger.warning("City run was stopped while %s. What was read is kept.", self.doing)
            raise
        logger.info("City run finished after %.0f seconds", time.monotonic() - started)

    def _run(self, *, campaign, folder, file, companies, sample, seed, **options):
        limit, extra_pages = options["limit"], options["extra_pages"]
        campaign = find_campaign(campaign)
        as_read = copy_of(campaign)
        if options["city"]:
            _move(campaign, options["city"])  # Saved with the research.
        # Everything that can be wrong is checked first, because reading takes minutes.
        folder = _new_folder() if folder is None else folder
        if not re.fullmatch(r"[a-z0-9_-]+", folder) or (settings.VAR_DIR / folder).exists():
            raise CommandError("Name a new folder: lower case letters, digits, - and _.")
        if sample < 1 or limit < 1:
            raise CommandError("The sample and the limit must be at least 1.")
        if warning := coverage_warning(campaign):
            raise CommandError(f"{warning} Then set the campaign's source city and region.")
        limits, copy = read_limits(campaign), load_copy(COPY)
        if campaign.persona not in copy["personas"]:
            raise CommandError(f"No approved copy for persona {campaign.persona}.")
        if campaign.locale != copy["locale"]:
            raise CommandError(f"No approved copy for locale {campaign.locale}.")
        criteria = json.loads(shortlist.CRITERIA.read_text(encoding="utf-8"))
        logger.info("City run started: %s, %s, var/%s", campaign.city, campaign.persona, folder)
        folder = settings.VAR_DIR / folder
        try:
            choose_steps(copy, campaign.as_settings())
            signal_age_limits(campaign.as_settings())
            today = timezone.localdate()
            self.doing = "loading the map"
            path = self._extract(campaign, file)
            found: list[str] = []
            if companies:
                run = import_targets(campaign, read_targets(Path(companies)), path)
                queue = [[item.candidate_id for item in sampled(run)]]
                for item in run.candidates.exclude(candidate_id__in=run.sample["ids"]):
                    reason = Candidate.Status(item.status).label
                    if item.status == Candidate.Status.NEARBY_CITY:  # A known distance is read.
                        reason = "In another town, and its distance is unknown"
                    self.stdout.write(f"Not read: {item.name}: {reason}")
            else:
                run = self._discover(campaign, path)
                found = research_queue(run, seed=seed)
                never = sum(not last_read(i) for i in run.candidates.filter(candidate_id__in=found))
                logger.info("%s employers to research, %s of them never read", len(found), never)
                queue = [found[n : n + STEP] for n in range(0, min(sample, len(found)), STEP)]
                queue = [ids[: sample - n * STEP] for n, ids in enumerate(queue)]
            folder.mkdir(parents=True, mode=0o700)
            fetcher = Fetcher(limits, settings.VAR_DIR / "cache")
            raw, refused, rows = [], [], []
            steps = queue or [[]]
            for number, ids in enumerate(steps, 1):
                self.doing = f"reading websites, step {number} of {len(steps)}"
                if not companies:
                    extend_sample(run, ids, seed=seed, population=len(found))
                    promote_sample(run)
                self.stdout.write(f"Reading the websites of {len(ids)} companies ...")
                audit_sample(run, fetcher, extra_pages=extra_pages, only=ids)
                _log_step(run, ids, f"Step {number} of {len(steps)}")
                raw = facts_on_file(campaign)
                facts, refused = shortlist.parse_usable(raw, {row["site_id"] for row in raw})
                rows = shortlist.build_shortlist(campaign, facts, criteria, today)
                if _usable(campaign, rows) >= limit:
                    break
            self.doing = "saving the order and the drafts"
            items = sampled(run)
            unread = items and not any(item.audit.get("website") == "read" for item in items)
            problem = (
                f"None of the {len(items)} websites could be read, so this city has no results. "
                "The reasons are listed above. Check the internet connection first."
            )
            # The facts come from the CRM, so there is nothing to import.
            with transaction.atomic():  # The campaign moves with its first results, or not at all.
                if options["city"]:
                    refuse_changed(as_read)  # Before the move overwrites what was changed.
                    campaign.save(update_fields=["city", *AREA, "updated_at"])
                saved = save_research(campaign, {}, rows, today)
                batch = Batch(limit, campaign.persona, estimated=True)
                if saved.run.results.exists():
                    # For each employer that is ready, as "Rank and draft" does. The limit only
                    # says how many are enough to stop reading.
                    everyone = max(limit, saved.run.results.count())
                    batch = create_sequences(saved.run, everyone, include_unverified=True)
                    batch.wanted = limit
                self._write(folder, raw, rows, batch, _report(run, rows, batch, refused))
                if unread and options["city"]:
                    raise CommandError(problem)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        except (SourceProblem, TargetProblem, shortlist.FactProblem, OSError) as error:
            raise CommandError(str(error)) from error
        if unread:
            raise CommandError(problem)

    def _extract(self, campaign, file: str | None) -> Path:
        sources = settings.VAR_DIR / "sources"
        return Path(file) if file else fetch_extract(campaign.regional_extract, sources)

    def _discover(self, campaign, path: Path) -> DiscoveryRun:
        run = discover(campaign, path)
        if run.coverage_warning:
            raise CommandError(run.coverage_warning)
        self.stdout.write(f"{run.source['attribution']}, {run.source['licence']}")
        return run

    def _write(self, folder: Path, raw: list[dict], rows: list[dict], batch: Batch, report: dict):
        _write_private(folder / "facts.csv", _csv(raw))
        _write_private(folder / "research_ranking.csv", _csv(shortlist.table(rows)))
        _write_private(folder / "sequences.csv", sequences_to_csv(batch.sequences))
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        _write_private(folder / "summary.json", text)
        drafts = report["drafts"]
        self.stdout.write(f"Ranked by the {ResearchRank.LABEL}.")
        for name in ("websites", "groups", "gaps"):
            self.stdout.write(f"{name.capitalize()}:")
            for label, count in report[name].items():
                self.stdout.write(f"  {label}: {count}")
        self.stdout.write(
            f"No known contact for {batch.persona}: {report['no_known_contact_for_persona']}"
        )
        self.stdout.write(
            f"Drafts: {drafts['messages']} for {drafts['employers']} employers, at least "
            f"{drafts['wanted']} wanted. Shortfall: {drafts['shortfall']}. Nothing was sent."
        )
        for problem in report["facts_not_used"]:
            self.stdout.write(f"Fact not used: {problem}")
        for problem in batch.problems:
            self.stdout.write(f"No draft: {problem}")
        self.stdout.write(f"Private results: {folder}")
