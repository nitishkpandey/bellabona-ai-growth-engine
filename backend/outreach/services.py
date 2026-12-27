"""Fill the approved template with facts from a frozen score result."""

import hashlib
import json
from pathlib import Path

from django.core.exceptions import ValidationError

from crm.models import DataClass, ScoreResult
from crm.scoring import EXCLUDE

from .models import Draft

COPY = Path(__file__).parent / "copy" / "email_de.json"


def _address_fact(result: ScoreResult) -> dict:
    """The one local detail the template states. It needs a source that says the same."""
    for item in result.evidence:
        supported = item["field"] == "listed_address" and item["value"] == result.address
        if supported and result.address and item["source_url"]:
            return item
    raise ValidationError(f"{result.site_ref}: the address has no matching source, so no draft.")


def create_email_draft(result: ScoreResult) -> tuple[Draft, bool]:
    """Return the draft and whether it is new. An existing draft is never overwritten."""
    copy = json.loads(COPY.read_text(encoding="utf-8"))
    settings = result.run.settings
    persona = settings["persona"]
    if result.run.data_class != DataClass.RESEARCH:
        raise ValidationError("Drafts are only made for research companies.")
    if result.eligibility == EXCLUDE:
        raise ValidationError(f"{result.site_ref} is excluded, so no draft.")
    if settings["locale"] != copy["locale"]:
        raise ValidationError(f"No approved copy for locale {settings['locale']}.")
    if persona not in copy["questions"]:
        raise ValidationError(f"No approved copy for persona {persona}.")

    fact = _address_fact(result)
    values = {
        "company": result.company_name,
        "address": result.address,
        "city": result.city,
        "question": copy["questions"][persona],
    }
    content = {name: copy[name].format(**values) for name in Draft.CONTENT}
    identity = [
        result.run.data_class,
        result.site_ref,
        persona,
        copy["channel"],
        copy["step"],
        copy["version"],
        content,
        fact["source_url"],
    ]
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    return Draft.objects.get_or_create(
        input_key=key,
        defaults={
            **content,
            "result": result,
            "persona": persona,
            "channel": copy["channel"],
            "step": copy["step"],
            "template_version": copy["version"],
            "provenance": [
                fact,
                {
                    "field": "product_description",
                    "value": "Fresh office lunch, chosen individually",
                    "source": copy["product_source"],
                },
            ],
        },
    )
