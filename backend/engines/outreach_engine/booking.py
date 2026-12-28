"""The invented calendar of the simulated call, and the simulated booking in the CRM.

Only a clear yes to the exact time books it, see qualification.py. No invitation is ever sent.
"""

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from outreach.models import SimulatedBooking, VoiceCall

from . import german


@dataclass(frozen=True)
class Calendar:
    """The slot rules from the copy file, in the campaign's time zone."""

    rules: dict
    time_zone: str

    def words(self, slot: dt.datetime) -> str:
        slot = slot.astimezone(ZoneInfo(self.time_zone))
        day = german.DAYS[slot.weekday()].capitalize()
        month = german.MONTHS[slot.month - 1].capitalize()
        clock = f"{slot.hour} Uhr" + (f" {slot.minute:02}" if slot.minute else "")
        zone = "Sommerzeit" if slot.dst() else "Zeit"
        return f"{day}, der {slot.day}. {month} {slot.year}, um {clock} mitteleuropäischer {zone}"

    def is_bookable(self, slot: dt.datetime, now: dt.datetime) -> bool:
        rules = self.rules
        opening, closing = dt.time(rules["opening_hour"]), dt.time(rules["closing_hour"])
        return (
            slot.weekday() < 5
            and slot.strftime("%m-%d") not in rules["closed_days"]
            and slot.date() > now.date()
            and opening <= slot.time() < closing
        )

    def next_slot(self, now: dt.datetime, after: dt.datetime | None = None) -> dt.datetime:
        """The next free time in the invented calendar, on a new day after a rejected one."""
        first = now.date() + dt.timedelta(self.rules["first_after_days"])
        day = max(first, after.date() + dt.timedelta(1)) if after else first
        hours = self.rules["hours"]
        hour = hours[1] if after and after.hour < hours[1] else hours[0]
        for offset in range(30):
            slot = dt.datetime.combine(
                day + dt.timedelta(offset), dt.time(hour), ZoneInfo(self.time_zone)
            )
            if self.is_bookable(slot, now):
                return slot
        raise ValueError("The calendar settings leave no free day.")


def save_booking(call: VoiceCall, starts_at: dt.datetime, time_zone: str) -> None:
    SimulatedBooking.objects.create(call=call, starts_at=starts_at, time_zone=time_zone)


def cancel_booking(call: VoiceCall) -> None:
    SimulatedBooking.objects.filter(call=call).delete()
