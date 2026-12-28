import logging
from collections.abc import Callable
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import FollowUpTask, Lead

logger = logging.getLogger(__name__)


class KeyReused(Exception):
    """The same submission key arrived with different details."""


class TooManyRequests(Exception):
    """One visitor or all together sent too much within an hour. Nothing was saved."""


@transaction.atomic
def save_submission(
    values: dict,
    new_per_hour: int | None = None,
    visitor_may_save: Callable[[], bool] = lambda: True,
) -> Lead:
    """Save the lead and its one task together. A retry returns the lead already saved.

    Only a new lead counts towards the limits, so a retry is never refused.
    """
    details = {name: value for name, value in values.items() if name != "submission_key"}
    lead, created = Lead.objects.get_or_create(
        submission_key=values["submission_key"], defaults=details
    )
    if created:
        if not visitor_may_save():
            raise TooManyRequests
        recent = Lead.objects.filter(created_at__gt=timezone.now() - timedelta(hours=1)).count()
        if new_per_hour is not None and recent > new_per_hour:
            raise TooManyRequests
        FollowUpTask.objects.create(lead=lead)
        logger.info("Inbound test lead %s saved", lead.pk)
    elif any(getattr(lead, name) != value for name, value in details.items()):
        raise KeyReused
    return lead


def remove_expired(keep_days: int) -> int:
    """Delete leads, with their tasks, that are older than the promised number of days."""
    expired = Lead.objects.filter(created_at__lt=timezone.now() - timedelta(days=keep_days))
    if not expired.exists():  # The usual case. Saves a write lock.
        return 0
    removed = expired.count()
    expired.delete()
    logger.info("Removed %s expired leads", removed)
    return removed
