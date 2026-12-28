"""Fill the approved template with facts from a frozen score result."""

import hashlib
import json
from pathlib import Path

from django.core.exceptions import ValidationError

from crm.models import CampaignRun, DataClass, Evidence, ScoreResult
from engines.lead_engine.scoring import EXCLUDE

from .models import Draft

COPY = Path(__file__).parent / "copy" / "email_de.json"


def load_copy(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def address_fact(result: ScoreResult) -> dict:
    """The one local detail the template states. It needs a source that says the same."""
    for item in result.evidence:
        supported = item["field"] == "listed_address" and item["value"] == result.address
        if supported and result.address and item["source_url"]:
            return item
    raise ValidationError(f"{result.site_ref}: the address has no matching source, so no draft.")


def fact_status(fact: dict) -> str:
    dated = f", dated {fact['event_date']}" if fact.get("event_date") else ""
    return f"{fact['confidence']}{dated}, checked {fact['checked_on']}"


def check_run(run: CampaignRun, copy: dict, personas: dict) -> None:
    """Only research runs, and only wording written for this language and persona."""
    if run.data_class != DataClass.RESEARCH:
        raise ValidationError("Drafts are only made for research companies.")
    if run.settings["locale"] != copy["locale"]:
        raise ValidationError(f"No approved copy for locale {run.settings['locale']}.")
    if run.settings["persona"] not in personas:
        raise ValidationError(f"No approved copy for persona {run.settings['persona']}.")


def check_result(result: ScoreResult, copy: dict, personas: dict) -> None:
    check_run(result.run, copy, personas)
    if result.eligibility == EXCLUDE:
        raise ValidationError(f"{result.site_ref} is excluded, so no draft.")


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
    return Draft.objects.get_or_create(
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
