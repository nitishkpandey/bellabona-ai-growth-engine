"""Saves requests from the comparison page, and deletes them when their time is over."""

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.db.models import Count, QuerySet
from django.utils import timezone

from inbound.models import Lead

from .followup import create_task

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
        create_task(lead)
        logger.info("Inbound test lead %s saved", lead.pk)
    elif any(getattr(lead, name) != value for name, value in details.items()):
        raise KeyReused
    return lead


def keep_days() -> int:
    """The hosted page promises its own number of days. The private CRM has another setting."""
    return settings.HOSTING["keep_days"] if settings.HOSTING else settings.LEAD_KEEP_DAYS


def expiry(days: int) -> datetime:
    """Requests from before this moment are past their time."""
    return timezone.now() - timedelta(days=days)


def current_leads() -> QuerySet[Lead]:
    """Requests that may still be used, even if the last cleanup failed."""
    return Lead.objects.filter(created_at__gte=expiry(keep_days()))


def requests_per_ad() -> dict[str, int]:
    """Current requests by the ad in the visitor's link. "" stands for requests without one."""
    rows = current_leads().order_by().values_list("creative_id").annotate(Count("pk"))
    return dict(rows)


def remove_expired(days: int) -> int:
    """Delete leads, with their tasks, that are older than the promised number of days."""
    expired = Lead.objects.filter(created_at__lt=expiry(days))
    if not expired.exists():  # The usual case. Saves a write lock.
        return 0
    removed = expired.count()
    expired.delete()
    logger.info("Removed %s expired leads", removed)
    return removed


def clean_up_every(seconds: float) -> threading.Thread:
    """Keep the deadline while the page runs, even if nobody visits or checks it."""

    def work():
        while True:
            try:
                remove_expired(keep_days())
            except DatabaseError:  # The next round tries again. The health page shows it too.
                logger.exception("Expired leads could not be removed")
            connection.close()
            time.sleep(seconds)

    thread = threading.Thread(target=work, name="cleanup", daemon=True)
    thread.start()
    return thread
