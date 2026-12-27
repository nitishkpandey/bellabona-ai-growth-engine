import logging

from django.db import transaction

from .models import FollowUpTask, Lead

logger = logging.getLogger(__name__)


class KeyReused(Exception):
    """The same submission key arrived with different details."""


@transaction.atomic
def save_submission(values: dict) -> Lead:
    """Save the lead and its one task together. A retry returns the lead already saved."""
    details = {name: value for name, value in values.items() if name != "submission_key"}
    lead, created = Lead.objects.get_or_create(
        submission_key=values["submission_key"], defaults=details
    )
    if created:
        FollowUpTask.objects.create(lead=lead)
        logger.info("Inbound test lead %s saved", lead.pk)
    elif any(getattr(lead, name) != value for name, value in details.items()):
        raise KeyReused
    return lead
