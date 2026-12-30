"""Fill the approved template with facts from a frozen score result, and save it as a draft."""

import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db.models import QuerySet

from crm.models import Evidence, ScoreResult
from engines.lead_engine.shortlist import same_address
from outreach.models import Draft

from .validation import check_result

COPY = Path(__file__).parent / "copy" / "email_de.json"


def load_copy(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def address_fact(result: ScoreResult) -> dict:
    """The one local detail the template states. It needs a source that says the same.

    A source may add postcode and town. The one that earlier drafts used comes first, because
    another source would make a second draft with the same text. Then one with exactly our words.
    """
    sources = [
        e
        for e in result.evidence
        if e["field"] == "listed_address" and e["source_url"] and _says(result, e["value"])
    ]
    if len(sources) > 1:
        earlier = Draft.objects.filter(result__site=result.site_id)
        used = {f.get("source_url") for facts in _provenance(earlier) for f in facts}
        sources.sort(key=lambda e: (e["source_url"] not in used, e["value"] != result.address))
    if sources:
        return sources[0]
    raise ValidationError(f"{result.site_ref}: the address has no matching source, so no draft.")


def _provenance(drafts: QuerySet[Draft]) -> Iterable[list[dict]]:
    return drafts.values_list("provenance", flat=True)


def _says(result: ScoreResult, sourced: str) -> bool:
    if not result.address or sourced == result.address:
        return bool(result.address)
    town_missing = re.search(r"\b\d{5}\W*$", sourced)  # The postcode could be anywhere.
    return not town_missing and same_address(result.address, result.city, sourced)


def fact_status(fact: dict) -> str:
    dated = f", dated {fact['event_date']}" if fact.get("event_date") else ""
    return f"{fact['confidence']}{dated}, checked {fact['checked_on']}"


def save_draft(
    result: ScoreResult,
    *,
    channel: str,
    step: int,
    copy: dict,
    content: dict,
    facts: list[dict],
    timing: str = "",
    selection: dict | None = None,
) -> tuple[Draft, bool]:
    """Return the draft and whether it is new. An existing draft is never overwritten."""
    persona = result.run.settings["persona"]
    identity = [
        result.run.data_class,
        result.site_ref,
        persona,
        channel,
        step,
        copy["version"],
        content,
        *(fact["source_url"] for fact in facts),
        # The same page with a newly dated signal is different evidence, so it needs a new review.
        *(f["event_date"] for f in facts if f["field"] == Evidence.Field.SIGNAL),
    ]
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    earlier = Draft.objects.filter(input_key=key).select_related("result__run").first()
    if earlier and earlier.result.run.campaign_id != result.run.campaign_id:
        # Text, edits and approval belong to the campaign they were made for.
        identity.append(result.run.campaign_id)
        key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    product = {
        "field": "product_description",
        "value": "Fresh office lunch, chosen individually",
        "source": copy["product_source"],
    }
    draft, created = Draft.objects.get_or_create(
        input_key=key,
        defaults={
            **content,
            "result": result,
            "persona": persona,
            "channel": channel,
            "step": step,
            "timing": timing,
            "template_version": copy["version"],
            "provenance": [*facts, product, *([selection] if selection else [])],
        },
    )
    draft.used_in.add(result)  # So each run can show its own drafts, also those used again.
    return draft, created


def create_email_draft(result: ScoreResult) -> tuple[Draft, bool]:
    """The single first email. Longer sequences are in sequences.py."""
    copy = load_copy(COPY)
    check_result(result, copy, copy["questions"])
    fact = address_fact(result)
    values = {
        "company": result.company_name,
        "address": result.address,
        "city": result.city,
        "question": copy["questions"][result.run.settings["persona"]],
    }
    return save_draft(
        result,
        channel=copy["channel"],
        step=copy["step"],
        copy=copy,
        content={name: copy[name].format(**values) for name in Draft.CONTENT},
        facts=[fact],
    )
