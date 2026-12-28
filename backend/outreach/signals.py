"""Which verified signals of a saved result are still current enough to write about."""

import datetime as dt

from crm.models import Evidence, ScoreResult
from crm.signals import signal_age_limits, why_not_fresh
from engines.lead_engine.signals import why_not_current

LOCAL = (Evidence.Scope.SITE, Evidence.Scope.CITY)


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
    return all(str(getattr(record, name)) == item[name] for name in names)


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
