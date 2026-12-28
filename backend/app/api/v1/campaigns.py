"""GET /api/v1/overview/: the numbers of the CRM's start page as JSON. It only reads.

{"campaigns": [{
    "id": 1, "city": "Musterstadt", "persona": "HR",
    "state": "completed",      or "no_saved_run": nothing was ranked for this city and persona
    "run_id": "29da237e-...",  null without a saved run, and so are the four numbers below
    "companies": 5,            companies researched
    "ready": 3,                ready for outreach research
    "drafts": 12,              drafts on file, null for a person who may not open drafts
    "qualified": 0             qualified leads
}]}

"ready" comes from the latest run that was ranked by research order. After a plain scoring run
that is an earlier one than "run_id", as the start page says too.

A saved run that found nobody is "completed" with zeros. The list holds the campaigns that this
person sees on the start page. 401 without a login, 403 for people who are not staff.
"""

from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe

from planning.overview import Summary, may_see_drafts, summarise, visible_campaigns


@csrf_exempt  # Nothing can be written here, so a wrong method gets 405 instead of a CSRF page.
@never_cache
def overview(request: HttpRequest) -> JsonResponse:
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in first."}, status=401)
    if not admin.site.has_permission(request):
        return JsonResponse({"error": "Only staff can read this."}, status=403)
    return _overview(request)


@require_safe
def _overview(request: HttpRequest) -> JsonResponse:
    with_drafts = may_see_drafts(request.user)
    summaries = [summarise(campaign) for campaign in visible_campaigns(request.user)]
    return JsonResponse({"campaigns": [_as_json(item, with_drafts) for item in summaries]})


def _as_json(summary: Summary, with_drafts: bool) -> dict:
    campaign, run = summary.campaign, summary.run
    return {
        "id": campaign.pk,
        "city": campaign.city,
        "persona": campaign.persona,
        "state": "completed" if run else "no_saved_run",
        "run_id": str(run.pk) if run else None,
        "companies": summary.companies if run else None,
        "ready": summary.ready if run else None,
        "drafts": summary.drafts if run and with_drafts else None,
        "qualified": summary.qualified if run else None,
    }
