"""Which verified signals of a saved result are still current enough to write about.

Three dates are kept apart:
* event_date: the day of the move, or the day a job advert was published. Only this shows age.
* checked_on: the day somebody read the page. It never makes old news current.
* today: the day the draft is made.
"""

import datetime as dt

from django.conf import settings as project
from django.core.exceptions import ValidationError

from crm.models import Evidence, ScoreResult
from discovery.extract import why_not_current

LOCAL = (Evidence.Scope.SITE, Evidence.Scope.CITY)


def signal_age_limits(settings: dict) -> dict[str, int]:
    """Days per signal type. The campaign's outreach settings override the project's defaults."""
    changes = (settings.get("outreach") or {}).get("signal_max_age_days", {})
    if not isinstance(changes, dict) or any(
        type(days) is not int or days < 0 for days in changes.values()
    ):
        raise ValidationError("signal_max_age_days needs a whole number of days per signal type.")
    return {**project.SIGNAL_MAX_AGE_DAYS, **changes}


def _is_recent(item: dict, limits: dict[str, int], today: dt.date) -> bool:
    """Dated, inside the limit, and already past when the page was read, which is not ahead."""
    if not item["event_date"] or item["value"] not in limits:
        return False
    event = dt.date.fromisoformat(item["event_date"])
    seen = dt.date.fromisoformat(item["checked_on"])
    return event <= seen <= today and (today - event).days <= limits[item["value"]]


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
