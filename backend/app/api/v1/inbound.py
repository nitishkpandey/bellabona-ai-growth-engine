"""Requests from the lunch calculator for the dashboard. Nothing here writes to anybody.

GET  /api/v1/inbound/               current requests, each with its one follow-up task, and how
                                    many came through each ad ("" without one, "ad" null if it
                                    is not on file or not for this account to see)
POST /api/v1/inbound/tasks/<task>/  status=done or open, user=<the "user" of the page>
POST /api/v1/inbound/<request>/delete/  user=<the "user" of the page>

Like the list in the admin, reading first deletes requests past their promised date. The public
calculator runs with other addresses (inbound/urls.py) and has none of this. Answers: 401 without
a login, 403 without the right or the CSRF token, 404 if there is no such current task, 409 if
another account is signed in than the page shows.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.admin.models import CHANGE, DELETION, LogEntry
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from creative.models import CreativeVersion
from crm.language import t
from engines.inbound_engine.lead_capture import (
    current_leads,
    keep_days,
    remove_expired,
    requests_per_ad,
)
from inbound.models import FollowUpTask, Lead
from inbound.transfer import deletion_note

from .staff import frame, may, staff_reads, staff_writes

NEWEST = 100
SEE_REQUESTS = "inbound.view_lead"
SEE_ADS = "creative.view_creativeversion"
SEE_TASKS = "inbound.view_followuptask"
CHANGE_TASKS = "inbound.change_followuptask"
DELETE_REQUESTS = "inbound.delete_lead"


@staff_reads(SEE_REQUESTS)
def requests(request: HttpRequest) -> JsonResponse:
    remove_expired(keep_days())
    found = current_leads().select_related("task")
    see_tasks = may(request.user, SEE_TASKS)
    return JsonResponse(
        {
            **frame(request.user),
            "total": found.count(),
            "calculator_url": settings.FORM_URL or None,
            "may_see_tasks": see_tasks,
            "may_delete": may(request.user, DELETE_REQUESTS),
            "may_follow_up": see_tasks and may(request.user, CHANGE_TASKS),
            "requests": [_request(lead, see_tasks) for lead in found[:NEWEST]],
            "may_see_ads": may(request.user, SEE_ADS),
            "ads": _per_ad(may(request.user, SEE_ADS))[:NEWEST],
        }
    )


def _per_ad(may_see_ads: bool) -> list[dict]:
    """How many of the current requests came through each ad. The most first."""
    counts = requests_per_ad()
    ads = CreativeVersion.objects.filter(creative_id__in=counts) if may_see_ads else []
    known = {
        ad.creative_id: {"id": ad.pk, "hook": ad.content["hook"], "language": ad.language}
        for ad in ads
    }
    return [
        {"creative_id": name, "requests": number, "ad": known.get(name)}
        for name, number in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


@staff_writes(SEE_TASKS, CHANGE_TASKS)
def follow_up(request: HttpRequest, task: int) -> JsonResponse:
    status = request.POST.get("status", "")
    with transaction.atomic():
        found = FollowUpTask.objects.filter(pk=task, lead__in=current_leads()).first()
        if not found:
            return JsonResponse({"error": t("This follow-up does not exist any more.")}, status=404)
        if status not in FollowUpTask.Status.values:
            return JsonResponse({"error": t("A follow-up is open or done.")}, status=400)
        found.status = status
        found.save()
        LogEntry.objects.log_actions(
            str(request.user.pk),
            FollowUpTask.objects.filter(pk=found.pk),
            CHANGE,
            f"{FollowUpTask.Status(status).label} on the dashboard",
            single_object=True,
        )
    return JsonResponse({"status": found.status})


@staff_writes(SEE_REQUESTS, DELETE_REQUESTS)
def delete_request(request: HttpRequest, lead: int) -> JsonResponse:
    """Before its date, for example because the person asked for it. The follow-up goes too."""
    with transaction.atomic():
        found = current_leads().filter(pk=lead).first()
        if not found:
            return JsonResponse({"error": t("This request does not exist any more.")}, status=404)
        LogEntry.objects.log_actions(
            str(request.user.pk),
            Lead.objects.filter(pk=lead),
            DELETION,
            deletion_note(found.submission_key),
            single_object=True,
        )
        found.delete()
    return JsonResponse({"status": "deleted"})


def _request(lead: Lead, see_tasks: bool) -> dict:
    task = getattr(lead, "task", None) if see_tasks else None
    delete_on = timezone.localdate(lead.created_at) + timedelta(days=keep_days())
    return {
        "id": lead.pk,
        "company": lead.company,
        "name": lead.name,
        "email": lead.email,
        "headcount": lead.headcount,
        "creative_id": lead.creative_id,
        "created_at": lead.created_at.isoformat(),
        "delete_on": delete_on.isoformat(),
        "task": {"id": task.pk, "title": t(task.title), "status": task.status} if task else None,
    }
