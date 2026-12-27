"""How long a buying signal counts. Discovery, scoring and outreach all use this one rule.

Three dates are kept apart:
* event_date: the day of the move, or the day a job advert was published. Only this shows age.
* checked_on: the day somebody read the page. It never makes old news current.
* today: the day of the decision.
"""

import datetime as dt

from django.conf import settings as project
from django.core.exceptions import ValidationError

VACANCY, MOVE = "office_or_hr_vacancy", "office_opening_or_move"


def signal_age_limits(settings: dict) -> dict[str, int]:
    """Days per signal type. The campaign's outreach settings override the project's defaults."""
    changes = (settings.get("outreach") or {}).get("signal_max_age_days", {})
    if not isinstance(changes, dict) or any(
        type(days) is not int or days < 0 for days in changes.values()
    ):
        raise ValidationError("signal_max_age_days needs a whole number of days per signal type.")
    return {**project.SIGNAL_MAX_AGE_DAYS, **changes}


def why_not_fresh(
    kind: str,
    event_date: dt.date | None,
    checked_on: dt.date,
    today: dt.date,
    limits: dict[str, int],
) -> str:
    """Empty for a current signal. Otherwise: old, planned, undated or not tracked."""
    if kind not in limits:
        return "not tracked"
    if event_date:
        if not event_date <= checked_on <= today:
            return "planned"  # Nobody has read about it since the day itself.
        return "old" if (today - event_date).days > limits[kind] else ""
    # A vacancy without a date is still evidence while the employer lists it. A move is not.
    listed = kind == VACANCY and 0 <= (today - checked_on).days <= limits[kind]
    return "" if listed else "undated"
