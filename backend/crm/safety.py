"""The single answer to "may this system act on the outside world?": no.

There is no sender, dialler or booking client anywhere in the project. Approval and
campaign settings are recorded, but neither can switch this decision on.
"""

from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

SIMULATION = "simulation"


@dataclass(frozen=True)
class Decision:
    allowed: bool
    external_actions: int
    reason: str


def external_action(*, approved: bool, requested_mode: str) -> Decision:
    return Decision(
        allowed=False,
        external_actions=0,
        reason=f"Blocked: simulation only (approved={approved}, requested={requested_mode}).",
    )


def is_working_database() -> bool:
    """Whether this is the CRM that people work in. Previews and invented records stay out of it."""
    database = Path(settings.DATABASES["default"]["NAME"]).resolve()
    return database == (settings.VAR_DIR / "crm.sqlite3").resolve()
