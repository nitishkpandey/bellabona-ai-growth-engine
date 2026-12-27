"""Draft a short sequence of messages for the best-ranked employers of a saved run.

The wording comes from a copy file. No AI model is used, and nothing here can send.
"""

from dataclasses import dataclass, field
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from crm.exports import rows_to_csv, yes_no
from crm.models import CampaignRun, ScoreResult
from crm.scoring import EXCLUDE, REVIEW
from crm.signals import signal_age_limits
from discovery.matching import same_company

from .models import Draft
from .services import (
    address_fact,
    check_result,
    check_run,
    fact_status,
    load_copy,
    save_draft,
)
from .signals import current_signals

COPY = Path(__file__).parent / "copy" / "sequence_de.json"


@dataclass
class Sequence:
    """The drafts for one employer, with the scoring result they were selected by.

    A saved draft keeps the result it was first made from, which may be from an older run.
    """

    result: ScoreResult
    drafts: list[Draft]


@dataclass
class Batch:
    """What a run produced, including everything that was left out."""

    wanted: int
    sequences: list[Sequence] = field(default_factory=list)
    new_drafts: int = 0
    unverified: int = 0
    excluded: int = 0
    duplicates: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def shortfall(self) -> int:
        return self.wanted - len(self.sequences)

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


@transaction.atomic
def create_sequence(result: ScoreResult) -> list[tuple[Draft, bool]]:
    """All messages for one employer, or none. Existing drafts are never overwritten."""
    copy, settings = load_copy(COPY), result.run.settings
    check_result(result, copy, copy["personas"])
    if not result.city:
        raise ValidationError(f"{result.site_ref}: the city is unknown, so no draft.")
    address = address_fact(result)
    fact = choose_opening_fact(result, copy["openers"])
    values = {"company": result.company_name, "address": result.address, "city": result.city}
    opener = copy["openers"].get(fact["value"]) or copy["openers"][address["field"]]
    values |= copy["personas"][settings["persona"]] | {"opener": opener.format(**values)}
    return [
        save_draft(
            result,
            channel=channel,
            step=step,
            copy=copy,
            content={name: message[name].format(**values) for name in Draft.CONTENT},
            # Every message names the company at this address; only the first uses the signal.
            facts=[fact] if step == 1 and fact != address else [address],
            timing=message["timing"],
        )
        for channel, step, message in choose_steps(copy, settings)
    ]


def create_sequences(run: CampaignRun, limit: int, include_unverified: bool = False) -> Batch:
    """Go down the ranking until enough distinct employers have a full sequence."""
    copy = load_copy(COPY)
    check_run(run, copy, copy["personas"])
    choose_steps(copy, run.settings)
    signal_age_limits(run.settings)  # Refuse unusable settings before the first draft.
    batch, chosen = Batch(wanted=limit), []
    for result in run.results.order_by("rank").select_related("run", "site__company"):
        if len(batch.sequences) == limit:
            break
        if result.eligibility == EXCLUDE:
            batch.excluded += 1
        elif result.eligibility == REVIEW and not include_unverified:
            batch.unverified += 1
        elif any(is_same_employer(result, other) for other in chosen):
            batch.duplicates += 1
        else:
            try:
                saved = create_sequence(result)
            except ValidationError as error:
                reason = "; ".join(error.messages).removeprefix(f"{result.site_ref}: ")
                batch.problems.append(f"{result.site_ref}: {reason}")
                continue
            chosen.append(result)
            batch.sequences.append(Sequence(result, [draft for draft, _ in saved]))
            batch.new_drafts += sum(created for _, created in saved)
    return batch


def _describe(fact: dict) -> str:
    return f"{fact['field']}: {fact['value']} ({fact_status(fact)})"


def _row(draft: Draft, result: ScoreResult) -> dict:
    """Text, sources and review come from the draft, everything about the lead from the run."""
    buyer = next(f["status"] for f in result.factors if f["factor"] == "buyer")
    return {
        "company": result.company_name,
        "site_id": result.site_ref,
        "rank": result.rank,
        "score": result.score,
        "eligibility": result.eligibility,
        "use": "qualified lead" if result.qualified else "internal preview",
        "persona": draft.persona,
        "verified_buyer": yes_no(buyer == "awarded"),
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
    return rows_to_csv([_row(draft, s.result) for s in sequences for draft in s.drafts])
