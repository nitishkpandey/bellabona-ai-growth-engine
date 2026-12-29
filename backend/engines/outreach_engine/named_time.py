"""An appointment somebody named, and how its parts fit together. The same for every language."""

import datetime as dt
from dataclasses import dataclass


@dataclass(frozen=True)
class NamedTime:
    """What a statement says about the appointment. Missing parts come from the proposal."""

    moment: dt.datetime | None = None  # None: no day or time was named, or it is unclear.
    unclear: bool = False  # Impossible, contradicting or several dates, or a limit.
    leftover: bool = False  # Contains a number that is no part of the appointment.


@dataclass
class Parts:
    """The times, dates and days found in one statement."""

    times: set[dt.time]
    dates: set[dt.date]
    days: set[dt.date]  # Named without a date, such as "tomorrow" or "on Tuesday".
    weekdays: set[int]
    wrong: bool  # An impossible or incomplete date, or only a limit such as "until ten".
    leftover: bool
    contrast: bool  # "Not Tuesday but Wednesday" names a time only to reject it.


def next_days(
    weekdays: set[int], current: dt.date, today: dt.date, next_week: bool
) -> set[dt.date]:
    """The next day with each weekday. The weekday of the proposal means the proposal."""
    if next_week:
        monday = today + dt.timedelta(7 - today.weekday())
        return {monday + dt.timedelta(day) for day in weekdays}
    found = {today + dt.timedelta((day - today.weekday() - 1) % 7 + 1) for day in weekdays}
    if current.weekday() in weekdays:
        found = {day for day in found if day.weekday() != current.weekday()} | {current}
    return found


def next_date(day: int, month: int, current: dt.date, today: dt.date) -> dt.date:
    """A date without its year. Raises ValueError for an impossible one."""
    if (day, month) == (current.day, current.month):
        return current
    date = dt.date(today.year, month, day)
    return date if date >= today else date.replace(year=today.year + 1)


def _without_rejected[Part](options: set[Part], proposed: Part) -> set[Part]:
    """In "not Tuesday, rather Wednesday" the rejected proposal is not the wish."""
    return options - {proposed} if len(options) > 1 else options


def settle(parts: Parts, current: dt.datetime) -> NamedTime:
    """One appointment from the parts, or unclear. An explicit date counts as it was said."""
    times, dates, days, weekdays = parts.times, parts.dates, parts.days, parts.weekdays
    if parts.contrast:
        times = _without_rejected(times, current.time())
        dates = _without_rejected(dates, current.date())
        days = _without_rejected(days, current.date())
        weekdays = weekdays - {current.weekday()}
    if parts.wrong or len(times) > 1 or len(dates) > 1 or (not dates and len(days) > 1):
        return NamedTime(unclear=True)
    if dates:
        [day] = dates
        if weekdays - {day.weekday()} or (not weekdays and days - {day} and not parts.contrast):
            return NamedTime(unclear=True)  # "Wednesday the 3rd" although the third is a Friday.
        days = dates
    if not times and not days:
        return NamedTime(leftover=parts.leftover)
    day, time = next(iter(days), current.date()), next(iter(times), current.time())
    return NamedTime(dt.datetime.combine(day, time, current.tzinfo), leftover=parts.leftover)
