"""The internal task behind every request. Nothing here sends a message."""

from django.db.models import QuerySet

from inbound.models import FollowUpTask, Lead


def create_task(lead: Lead) -> FollowUpTask:
    return FollowUpTask.objects.create(lead=lead)


def open_tasks(leads: QuerySet[Lead]) -> QuerySet[FollowUpTask]:
    """Tasks of these requests that nobody has finished yet."""
    return FollowUpTask.objects.filter(lead__in=leads, status=FollowUpTask.Status.OPEN)
