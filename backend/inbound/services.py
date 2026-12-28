import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import FollowUpTask, Lead

logger = logging.getLogger(__name__)


class KeyReused(Exception):
    """The same submission key arrived with different details."""


class TooManyRequests(Exception):
    """More new requests in one hour than the limit allows. Nothing was saved."""


@transaction.atomic
def save_submission(values: dict, new_per_hour: int | None = None) -> Lead:
    """Save the lead and its one task together. A retry returns the lead already saved."""
    details = {name: value for name, value in values.items() if name != "submission_key"}
    lead, created = Lead.objects.get_or_create(
        submission_key=values["submission_key"], defaults=details
    )
    if created:
        recent = Lead.objects.filter(created_at__gt=timezone.now() - timedelta(hours=1)).count()
        if new_per_hour is not None and recent > new_per_hour:
            raise TooManyRequests
        FollowUpTask.objects.create(lead=lead)
        logger.info("Inbound test lead %s saved", lead.pk)
    elif any(getattr(lead, name) != value for name, value in details.items()):
        raise KeyReused
    return lead
