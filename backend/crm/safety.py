"""The single answer to "may this system act on the outside world?": no.

There is no sender, dialler or booking client anywhere in the project. Approval and
campaign settings are recorded, but neither can switch this decision on.
"""

from dataclasses import dataclass

SIMULATION = "simulation"
EXAMPLE = "example-"  # The ID of every invented employer of a new database begins like this.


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
