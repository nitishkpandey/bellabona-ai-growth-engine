"""Draft a short sequence of messages for the best-ranked employers of a saved run.

The wording comes from a copy file. No AI model is used, and nothing here can send.
"""

from collections import Counter
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from crm.coverage import same_place
from crm.examples import without_examples
from crm.models import CampaignRun, ScoreResult
from discovery.models import ResearchRank
from engines.lead_engine.deduplication import same_company
from engines.lead_engine.export import rows_to_csv, yes_no
from engines.lead_engine.scoring import ELIGIBLE, EXCLUDE, REVIEW
from engines.lead_engine.signals import signal_age_limits
from outreach.models import Draft

from .personalisation import (
    address_fact,
    canteen_fact,
    fact_status,
    load_copy,
    save_draft,
    staff_facts,
    stated_value,
)
from .validation import check_result, check_run, current_signals

COPY = Path(__file__).parent / "copy" / "sequence_de.json"
ENGLISH = Path(__file__).parent / "copy" / "sequence_en.json"  # For reading only, never a draft.
SHARE = 4  # One in four eats along in the example of the second email.


@dataclass
class Sequence:
    """The drafts for one employer, with the scoring result they were selected by.

    A saved draft keeps the result it was first made from, which may be from an older run.
    """

    result: ScoreResult
    drafts: list[Draft]
    estimate: ResearchRank | None = None  # Set if the estimated order chose this employer.


@dataclass
class Batch:
    """What a run produced, including everything that was left out."""

    wanted: int
    persona: str = ""
    sequences: list[Sequence] = field(default_factory=list)
    new_drafts: int = 0
    unverified: int = 0
    excluded: int = 0
    duplicates: int = 0
    problems: list[str] = field(default_factory=list)
    estimated: bool = False  # Chosen by the research order instead of the official score.
    incomplete: int = 0
    other_contact: Counter = field(default_factory=Counter)  # By the kind of contact known.
    to_role: int = 0  # Employers whose drafts go to the role, because no such person is known.
    unresearched: int = 0
    tied: int = 0  # Not chosen, although as good as the last one chosen.

    @property
    def shortfall(self) -> int:
        return max(self.wanted - len(self.sequences), 0)

    @property
    def drafts(self) -> list[Draft]:
        return [draft for sequence in self.sequences for draft in sequence.drafts]


def choose_steps(copy: dict, settings: dict) -> list[tuple[str, int, dict]]:
    """The channels and number of steps the campaign asks for, if there is copy for them."""
    outreach = settings.get("outreach") or {}
    count, channels = outreach.get("steps_per_channel"), outreach.get("channels")
    if type(count) is not int or not isinstance(channels, list) or not channels:
        raise ValidationError("The campaign's outreach settings need steps and channels.")
    steps = []
    for channel in dict.fromkeys(channels):
        messages = copy["channels"].get(channel, [])
        if not 1 <= count <= len(messages):
            raise ValidationError(f"No approved copy for {count} steps on {channel}.")
        steps += [(channel, n, message) for n, message in enumerate(messages[:count], start=1)]
    return steps


def is_same_employer(left: ScoreResult, right: ScoreResult) -> bool:
    same_record = left.site.company_id == right.site.company_id
    return same_record or same_company(left.company_name, right.company_name)


def choose_opening_fact(result: ScoreResult, openers: dict[str, str]) -> dict:
    """The newest current signal is the best reason to write. Otherwise the published address."""
    signals = current_signals(result, timezone.localdate())
    return next((item for item in signals if item["value"] in openers), address_fact(result))


def _stated(message: dict, facts: list[dict]) -> list[dict]:
    """The facts this message needs. The first is its opening, or the address it is about."""
    body, address = message["body"], next(f for f in facts if f["field"] == "listed_address")
    opening = facts[0] if "{opener}" in body else address
    blanks: dict[str, tuple[str, ...]] = {
        "canteen": ("{question}", "{short_question}"),
        "site_staff": ("{example}", "{scale}"),
    }
    if opening is address:
        blanks["site_staff"] += ("{opener}",)
    others = [f for f in facts if any(blank in body for blank in blanks.get(f["field"], ()))]
    return [opening, *others]


def _number(value: int, copy: dict) -> str:
    return f"{value:,}".replace(",", "." if copy["locale"].startswith("de") else ",")


def _staff(facts: list[dict], copy: dict) -> dict[str, str]:
    """One number, or two from different sources, with the year if the sources give one."""

    def said(numbers: list[int]) -> str:
        written = [_number(number, copy) for number in numbers]
        if len(set(written)) == 1:
            return written[0]
        return copy["range"].format(low=written[0], high=written[-1])

    staff = [int(fact["value"]) for fact in facts]
    years = {(fact.get("event_date") or "")[:4] for fact in facts}
    year = years.pop() if len(years) == 1 else ""
    return {
        "staff": said(staff),
        "meals": said([round(number / SHARE) for number in staff]),
        "as_of": copy["as_of"].format(year=year) if year and "as_of" in copy else "",
    }


def _fill(copy: dict, message: dict, result: ScoreResult, persona: str, facts: list[dict]) -> dict:
    """The text with exactly these facts. The first one is the opening."""
    known = {fact["field"] for fact in facts}
    values = {"company": result.company_name, "address": result.address, "city": result.city}
    opener, size, example, scale = facts[0]["value"], "", "", ""
    if staff := [fact for fact in facts if fact["field"] == "site_staff"]:
        values |= _staff(staff, copy)
        example = copy["example"].format(**values)
        scale = copy.get("scale", "").format(**values)
        if opener not in copy["openers"]:
            opener, size = "site_staff", copy.get("size", "")
    opener = copy["openers"].get(opener) or copy["openers"]["listed_address"]
    texts = copy["personas"][persona]
    if "canteen" in known:
        texts = texts | {name: text.format(**values) for name, text in copy["canteen"].items()}
    values |= texts | {"opener": opener.format(**values), "example": example, "scale": scale}
    values["size"] = size
    values["industry_tip"] = copy.get("industry_tips", {}).get(result.industry, "")
    return {name: message[name].format(**values) for name in Draft.CONTENT}


@cache
def _both_copies() -> dict[str, tuple[dict, dict]]:
    """German and English by version. Drafts of earlier runs keep the wording they had."""
    pairs = [
        tuple(load_copy(path.with_name(f"{path.stem}{old}.json")) for path in (COPY, ENGLISH))
        for old in ("", "_1", "_2")
    ]
    return {german["version"]: (german, english) for german, english in pairs}


def in_english(draft: Draft) -> dict | None:
    """The same message in English, from the same facts. None if the German text was changed."""
    copies = _both_copies().get(draft.template_version)
    if not copies:
        return None
    facts = [fact for fact in draft.provenance if "source_url" in fact]
    try:
        ours, reading = (
            _fill(
                copy,
                copy["channels"][draft.channel][draft.step - 1],
                draft.result,
                draft.persona,
                facts,
            )
            for copy in copies
        )
    except (KeyError, IndexError):  # A persona or message that the copy no longer has.
        return None
    return reading if all(getattr(draft, name) == text for name, text in ours.items()) else None


@transaction.atomic
def create_sequence(
    result: ScoreResult, estimate: ResearchRank | None = None
) -> list[tuple[Draft, bool]]:
    """All messages for one employer, or none. Existing drafts are never overwritten."""
    copy, settings = load_copy(COPY), result.run.settings
    check_result(result, copy, copy["personas"])
    if not result.city:
        raise ValidationError(f"{result.site_ref}: the city is unknown, so no draft.")
    opening, address = choose_opening_fact(result, copy["openers"]), address_fact(result)
    staff = staff_facts(result, _counted(estimate) if estimate else None)
    others = [*filter(None, [canteen_fact(result)]), *staff]
    known = [opening, *([address] if opening != address else []), *others]
    drafts = []
    for channel, step, message in choose_steps(copy, settings):
        # Only what the message states, and the address, which says what office it is about.
        facts = _stated(message, known)
        drafts.append(
            save_draft(
                result,
                channel=channel,
                step=step,
                copy=copy,
                content=_fill(copy, message, result, settings["persona"], facts),
                facts=facts,
                timing=message["timing"],
                selection=_selection(estimate) if estimate else None,
            )
        )
    return drafts


def _counted(estimate: ResearchRank) -> str:
    """The staff number that earned points, such as "120" or "120-180", or "" if none did."""
    facts = estimate.why.get("facts", [])
    return next((f["values"]["number"] for f in facts if f["factor"] == "local_size"), "")


def _selection(estimate: ResearchRank) -> dict:
    points = f"{estimate.points:g} points"
    return {
        "field": "selection",
        "value": f"Estimated research rank {estimate.rank} when drafted, {points}, not verified",
        "source": f"run {estimate.run_id}",
    }


def _ranked_run(run: CampaignRun) -> CampaignRun | None:
    """The newest run for the same campaign and city that has a research order."""
    runs = CampaignRun.objects.filter(campaign=run.campaign_id, research_ranks__isnull=False)
    runs = without_examples(runs, "results__site_ref")
    city = run.settings["city"]
    return next((r for r in runs.distinct() if same_place(r.settings["city"], city)), None)


def _merit(result: ScoreResult, estimate: ResearchRank | None) -> tuple:
    """Everything the order rests on, except the identifier that separates equals."""
    if estimate and result.eligibility != ELIGIBLE:
        return estimate.group, estimate.points, len(estimate.missing.split("; "))
    return result.eligibility, result.score, result.low_priority


@transaction.atomic
def create_sequences(run: CampaignRun, limit: int, include_unverified: bool = False) -> Batch:
    """Go down the ranking until enough distinct employers have a full sequence.

    Unverified employers all have about the same official score. A preview therefore follows the
    estimated research order saved with the run, after the verified employers. Without an order,
    equals are never picked by name. A preview needs no known person: it names none, and says
    that somebody has to find the recipient first.
    """
    copy = load_copy(COPY)
    check_run(run, copy, copy["personas"])
    choose_steps(copy, run.settings)
    signal_age_limits(run.settings)  # Refuse unusable settings before the first draft.
    results = run.results.order_by("rank").select_related("run", "site__company")
    estimates = {}
    known = {e.result_id: e for e in ResearchRank.objects.filter(run=run)}
    if include_unverified:
        estimates = known
        if not estimates and (ranked := _ranked_run(run)):
            raise ValidationError(
                f"This run has no research order, but run {ranked.pk} has one. Name that run with "
                "--run, or save the order again: rank_research --save."
            )
    if estimates:
        results = sorted(
            results,
            key=lambda r: (
                r.eligibility != ELIGIBLE,
                estimates[r.pk].rank if r.pk in estimates and r.eligibility != ELIGIBLE else 0,
            ),
        )
    batch, chosen, last = Batch(limit, run.settings["persona"], estimated=bool(estimates)), [], None
    for result in results:
        estimate = estimates.get(result.pk)
        if len(batch.sequences) == limit:
            if _merit(result, estimate) != last:
                break
            batch.tied += not any(is_same_employer(result, other) for other in chosen)
        elif result.eligibility == EXCLUDE:
            batch.excluded += 1
        elif estimates and not estimate and result.eligibility != ELIGIBLE:
            batch.unresearched += 1
        elif estimate and estimate.group != "ready" and result.eligibility != ELIGIBLE:
            batch.incomplete += 1
        elif result.eligibility == REVIEW and not include_unverified:
            batch.unverified += 1
        elif not include_unverified and (rank := known.get(result.pk)) and not rank.persona_contact:
            batch.other_contact[rank.contact_kind] += 1  # Verified, but nobody for this persona.
        elif any(is_same_employer(result, other) for other in chosen):
            batch.duplicates += 1
        else:
            try:
                saved = create_sequence(result, estimate)
            except ValidationError as error:
                reason = "; ".join(error.messages).removeprefix(f"{result.site_ref}: ")
                batch.problems.append(f"{result.site_ref}: {reason}")
                continue
            chosen.append(result)
            last = _merit(result, estimate)
            batch.sequences.append(Sequence(result, [draft for draft, _ in saved], estimate))
            batch.to_role += bool(estimate and not estimate.persona_contact)
            batch.new_drafts += sum(created for _, created in saved)
    if include_unverified and not estimates and batch.tied:
        raise ValidationError(
            f"{batch.tied + 1} or more employers share the last place, and only their name would "
            "decide. Save a research order first: rank_research --save."
        )
    return batch


def _describe(fact: dict) -> str:
    return f"{fact['field']}: {stated_value(fact)} ({fact_status(fact)})"


def _row(draft: Draft, result: ScoreResult, estimate: ResearchRank | None) -> dict:
    """Text, sources and review come from the draft, everything about the lead from the run."""
    buyer = next(f["status"] for f in result.factors if f["factor"] == "buyer")
    return {
        "company": result.company_name,
        "site_id": result.site_ref,
        "rank": result.rank,
        "score": result.score,
        "selected_by": ResearchRank.LABEL if estimate else "official score",
        "research_rank": estimate.rank if estimate else "",
        "research_points": estimate.points if estimate else "",
        "eligibility": result.eligibility,
        "use": "qualified lead" if result.qualified else "internal preview",
        "persona": draft.persona,
        "verified_buyer": yes_no(buyer == "awarded"),
        "recipient": "the role only, find the person first"
        if estimate and not estimate.persona_contact
        else "a person in this role is on file",
        "channel": draft.channel,
        "step": draft.step,
        "timing": draft.timing,
        "subject": draft.subject,
        "body": draft.body,
        "status": draft.status,
        "reviewed_at": str(draft.reviewed_at or ""),
        "evidence": " | ".join(_describe(f) for f in draft.provenance if "source_url" in f),
        "evidence_links": " | ".join(
            f["source_url"] for f in draft.provenance if "source_url" in f
        ),
        "written_by": f"fixed template {draft.template_version}, no AI model",
        "outbound_allowed": "no",
        "run_id": str(result.run_id),
    }


def sequences_to_csv(sequences: list[Sequence]) -> str:
    return rows_to_csv([_row(draft, s.result, s.estimate) for s in sequences for draft in s.drafts])
