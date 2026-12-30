"""What must hold before a message is written: the run, the employer and how current a signal is."""

import datetime as dt
from collections.abc import Iterable

from django.core.exceptions import ValidationError

from crm.models import CampaignRun, DataClass, Evidence, ScoreResult
from engines.lead_engine.scoring import EXCLUDE
from engines.lead_engine.signals import signal_age_limits, why_not_current, why_not_fresh

LOCAL = (Evidence.Scope.SITE, Evidence.Scope.CITY)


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


def _is_recent(item: dict, limits: dict[str, int], today: dt.date) -> bool:
    """A message needs a published date, so an undated vacancy is not enough here."""
    if not item["event_date"]:
        return False
    event = dt.date.fromisoformat(item["event_date"])
    seen = dt.date.fromisoformat(item["checked_on"])
    return not why_not_fresh(item["value"], event, seen, today, limits)


def _is_unchanged(item: dict, record: Evidence) -> bool:
    """The frozen copy still says what the live record says."""
    names = ("value", "scope", "source_url", "event_date")
    return all(str(getattr(record, name) or "") == (item[name] or "") for name in names)


def still_on_file(result: ScoreResult, items: list[dict]) -> list[dict]:
    """Facts of a saved run that nobody has corrected or withdrawn since."""
    fields = {item["field"] for item in items}
    records = list(Evidence.objects.filter(site=result.site, field__in=fields))
    return [
        item
        for item in items
        if any(r.field == item["field"] and _is_unchanged(item, r) for r in records)
    ]


def said_otherwise_since(result: ScoreResult, field: str, scopes: Iterable[str]) -> bool:
    """A value on file that the saved run did not know. An import adds it beside the earlier one."""
    known = {item["value"] for item in result.evidence if item["field"] == field}
    live = Evidence.objects.filter(site=result.site, field=field, scope__in=scopes)
    return live.exclude(value__in=known).exists()


def current_signals(result: ScoreResult, today: dt.date) -> list[dict]:
    """Verified local signals that are recent and not withdrawn, newest first."""
    limits = signal_age_limits(result.run.settings)
    records = [
        (record, why_not_current(record.value, record.excerpt, today))
        for record in Evidence.objects.filter(
            site=result.site,
            field=Evidence.Field.SIGNAL,
            confidence=Evidence.Confidence.VERIFIED,
        )
    ]
    cancelled = {record.value for record, reason in records if reason == "cancelled"}
    found = [
        item
        for item in result.evidence
        if item["field"] == Evidence.Field.SIGNAL
        and item["confidence"] == Evidence.Confidence.VERIFIED
        and item["scope"] in LOCAL
        and item["source_url"]
        and item["value"] not in cancelled
        and _is_recent(item, limits, today)
        and any(not reason and _is_unchanged(item, record) for record, reason in records)
    ]
    return sorted(found, key=lambda item: item["event_date"], reverse=True)
