"""Fill the approved template with facts from a frozen score result, and save it as a draft."""

import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.db.models import QuerySet

from crm.models import Evidence, ScoreResult
from engines.lead_engine.shortlist import not_from_here, same_address
from outreach.models import Draft

from .validation import check_result, said_otherwise_since, still_on_file

COPY = Path(__file__).parent / "copy" / "email_de.json"
CLOSE = 1.5  # Two staff numbers further apart than this say too little to be stated.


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
    sources = still_on_file(result, sources)
    if len(sources) > 1:
        used = _used_sources(result, "listed_address")
        sources.sort(key=lambda e: (e["source_url"] not in used, e["value"] != result.address))
    if sources:
        return sources[0]
    raise ValidationError(f"{result.site_ref}: the address has no matching source, so no draft.")


def staff_facts(result: ScoreResult, counted: str | None) -> list[dict]:
    """The staff at this office, as the order counted it. Without an order, the official number.

    Where sources disagree, the order counted a range such as "136-150". It is stated with one
    source for each end, and only if they are close. Otherwise no number is stated.
    """
    ends = (str(result.site_staff) if counted is None else counted).split("-")
    found = [
        e
        for e in result.evidence
        if e["field"] == Evidence.Field.SITE_STAFF
        and e["scope"] == Evidence.Scope.SITE
        and e["source_url"]
        and e["value"].isdecimal()
    ]
    if said_otherwise_since(result, Evidence.Field.SITE_STAFF, [Evidence.Scope.SITE]):
        return []
    found = [e for e in still_on_file(result, found) if _is_about_here(result, e)]
    facts = [_source_used_before(result, [e for e in found if e["value"] == end]) for end in ends]
    stated = [fact for fact in facts if fact]
    if len(stated) != len(ends):
        return []
    different = len({urlsplit(fact["source_url"]).hostname for fact in stated}) == len(stated)
    close = int(ends[-1]) <= CLOSE * int(ends[0])
    return stated if different and close else []


def _is_about_here(result: ScoreResult, fact: dict) -> bool:
    """The order ignores a page whose words place the number elsewhere, so it is no source."""
    region = result.run.settings.get("region", "")
    pages = Evidence.objects.filter(
        site=result.site, **{name: fact[name] for name in ("field", "value", "scope", "source_url")}
    )
    quotes = [{"value": fact["value"], "excerpt": page.excerpt} for page in pages]
    return any(not not_from_here(quote, result.city, region) for quote in quotes)


def canteen_fact(result: ScoreResult) -> dict | None:
    """A documented canteen of the company, if possible at this office. None if sources disagree."""
    found = [e for e in result.evidence if e["field"] == Evidence.Field.CANTEEN and e["source_url"]]
    if any(e["value"] != "yes" for e in found):
        return None
    if said_otherwise_since(result, Evidence.Field.CANTEEN, Evidence.Scope.values):
        return None
    found = still_on_file(result, found)
    here = [e for e in found if e["scope"] == Evidence.Scope.SITE]
    return _source_used_before(result, here or found)


def _source_used_before(result: ScoreResult, found: list[dict]) -> dict | None:
    """Another source would make a second draft with the same text."""
    if len(found) > 1:
        used = _used_sources(result, found[0]["field"])
        found = sorted(found, key=lambda e: e["source_url"] not in used)
    return found[0] if found else None


def _used_sources(result: ScoreResult, field: str) -> set[str]:
    earlier = Draft.objects.filter(result__site=result.site_id)
    return {f["source_url"] for facts in _provenance(earlier) for f in facts if f["field"] == field}


def _provenance(drafts: QuerySet[Draft]) -> Iterable[list[dict]]:
    return drafts.values_list("provenance", flat=True)


def _says(result: ScoreResult, sourced: str) -> bool:
    if not result.address or sourced == result.address:
        return bool(result.address)
    town_missing = re.search(r"\b\d{5}\W*$", sourced)  # The postcode could be anywhere.
    return not town_missing and same_address(result.address, result.city, sourced)


def stated_value(fact: dict) -> str:
    """What the fact says in words. A canteen of the company is not one at this office."""
    elsewhere = fact["field"] == Evidence.Field.CANTEEN and fact.get("scope") != Evidence.Scope.SITE
    if elsewhere and fact["value"] == "yes":
        whose = "the company or its group" if fact.get("scope") == "group" else "the company"
        return f"{whose} has a canteen, but not known whether here"
    return fact["value"]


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
        *(f["scope"] for f in facts if f["field"] == Evidence.Field.CANTEEN),
    ]
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    earlier = Draft.objects.filter(input_key=key).select_related("result__run").first()
    if earlier and earlier.result.run.campaign_id != result.run.campaign_id:
        # Text, edits and approval belong to the campaign they were made for.
        identity.append(result.run.campaign_id)
        key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    product = {
        "field": "product_description",
        "value": copy.get("product", "Fresh office lunch, chosen individually"),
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
