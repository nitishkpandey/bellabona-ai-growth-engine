"""Where the dashboard shows what an admin page used to show. Old addresses lead there."""

from uuid import UUID

from django.http import HttpRequest
from django.urls import reverse

from crm.models import ScoreResult

from .navigation import is_built, overview_url

LISTS = {
    "index": "dashboard",
    "app_list": "dashboard",
    "crm_campaign_changelist": "dashboard",
    "crm_campaignrun_changelist": "dashboard-leads",
    "crm_scoreresult_changelist": "dashboard-leads",
    "outreach_draft_changelist": "dashboard-outreach",
    "outreach_voicecall_changelist": "dashboard-voice",
    "outreach_voicecall_change": "dashboard-voice",
    "creative_creativeversion_changelist": "dashboard-creatives",
    "creative_performanceresult_changelist": "dashboard-creatives",
    "inbound_lead_changelist": "dashboard-inbound",
    "inbound_lead_change": "dashboard-inbound",
    "inbound_followuptask_changelist": "dashboard-inbound",
    "inbound_followuptask_change": "dashboard-inbound",
}
RECORDS = {
    "crm_campaign_change": "dashboard-campaign",
    "crm_campaignrun_change": "dashboard-run",
    "outreach_draft_change": "dashboard-draft",
    "creative_creativeversion_change": "dashboard-creative",
}


def new_address(request: HttpRequest) -> str | None:
    """None for a page that has not moved, for a form that is sent, and without the dashboard."""
    match = request.resolver_match
    if request.method != "GET" or not match or not is_built():
        return None
    name, record = match.url_name or "", match.kwargs.get("object_id", "")
    if name in ("index", "app_list"):
        return overview_url()
    if name in LISTS:
        return reverse(LISTS[name])
    if name in RECORDS:
        try:
            whole = UUID(record) if name == "crm_campaignrun_change" else int(record)
        except ValueError:
            return None  # The admin says that there is no such record.
        return reverse(RECORDS[name], args=[whole])
    if name == "crm_scoreresult_change" and record.isdecimal():
        result = ScoreResult.objects.filter(pk=record).first()
        return reverse("dashboard-employer", args=[result.run_id, result.pk]) if result else None
    return None
