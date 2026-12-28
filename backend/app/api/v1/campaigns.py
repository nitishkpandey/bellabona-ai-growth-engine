"""GET /api/v1/overview/: what the dashboard shows, as JSON. It only reads.

{"user": "founder",
 "sections": [{"label": "Overview", "url": "/dashboard/"}],   the ones this person may open
 "logout_url": "/admin/logout/",
 "may_see_campaigns": true,
 "campaigns": [{
    "id": 1, "city": "Musterstadt", "persona": "HR",
    "state": "completed",      or "no_saved_run": nothing was ranked for this city and persona
    "run_id": "29da237e-...",  null without a saved run, and so are the four numbers below
    "companies": 5,            companies researched
    "ready": 3,                ready for outreach research
    "drafts": 12,              drafts on file, null for a person who may not open drafts
    "qualified": 0,            qualified leads
    "saved_at": "2026-12-28T21:14:05+00:00",  null without a saved run
    "synthetic": true,         invented employers, null without a saved run
    "notes": [],               what to know about this run, as sentences
    "employers": [{"id": 7, "name": "...", "rank": 1, "state": "ready", "fit": "...",
                   "evidence": "...", "missing": "", "url": "/admin/..."}],
    "forecast": {"companies": 3, "target": 20, "spend": "..."},  null without a market plan
    "links": {"run": "/admin/...", "runs": ..., "drafts": ..., "campaign": ...,
              "launch_plan": ..., "refresh": ...}   null where this person or campaign has none
 }],
 "engines": [{"title": "Ads", "url": "/admin/...", "facts": [{"label": "...", "count": 2}],
              "links": [{"label": "...", "url": "..."}]}]}

"ready" comes from the latest run that was ranked by research order. After a plain scoring run
that is an earlier one than "run_id", and then "notes" says so.

A saved run that found nobody is "completed" with zeros. "employers" holds the best ten that are
ready and the next ten that are not. "refresh" takes a POST with a CSRF token. 401 without a
login, 403 for people who are not staff.
"""

from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe

from crm.models import Campaign
from discovery.models import ResearchRank
from planning.navigation import section_url, sections_for
from planning.overview import (
    REFRESH,
    engine_cards,
    is_invented,
    may_see_campaigns,
    may_see_drafts,
    panel,
    visible_campaigns,
)
from planning.templatetags.plan_format import euro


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
    user = request.user
    return JsonResponse(
        {
            "user": user.get_username(),
            "sections": [
                {"label": section.label, "url": section_url(section)}
                for section in sections_for(user)
            ],
            "logout_url": reverse("admin:logout"),
            "may_see_campaigns": may_see_campaigns(user),
            "campaigns": [_campaign(campaign, user) for campaign in visible_campaigns(user)],
            "engines": [_engine(card) for card in engine_cards(user)],
        }
    )


def _campaign(campaign: Campaign, user) -> dict:
    shown = panel(campaign)
    run = shown["run"]
    ranks = [*shown["top"], *shown["open"]] if run else []
    forecast = shown["forecast"]
    return {
        "id": campaign.pk,
        "city": campaign.city,
        "persona": campaign.persona,
        "state": "completed" if run else "no_saved_run",
        "run_id": str(run.pk) if run else None,
        "companies": shown["companies"] if run else None,
        "ready": shown["ready"] if run else None,
        "drafts": shown["drafts"] if run and may_see_drafts(user) else None,
        "qualified": shown["qualified"] if run else None,
        "saved_at": run.created_at.isoformat() if run else None,
        "synthetic": is_invented(run) if run else None,
        "notes": _notes(shown) if run else [],
        "employers": [_employer(rank) for rank in ranks],
        "forecast": forecast and {**forecast, "spend": euro(forecast["spend"])},
        "links": _links(shown, user),
    }


def _notes(shown: dict) -> list[str]:
    notes = []
    if shown["changed"]:
        notes.append(
            "The campaign was changed after this run. Rank again to see results for its "
            "settings of today."
        )
    if shown["companies"] and not shown["ordered"]:
        notes.append(
            "The employers were scored but never put in research order, so none can be "
            "research-ready yet. Rank them to see which are."
        )
    if shown["order_from"]:
        notes.append(
            "This run has no research order. The order comes from the earlier run "
            f"{shown['order_from'].pk} and its settings."
        )
    if shown["run"].coverage_warning:
        notes.append(shown["run"].coverage_warning)
    return notes


def _employer(rank: ResearchRank) -> dict:
    return {
        "id": rank.result_id,
        "name": rank.result.company_name,
        "rank": rank.rank,
        "state": rank.group,
        "fit": rank.fit,
        "evidence": rank.evidence_quality,
        "missing": rank.missing,
        "url": reverse("admin:crm_scoreresult_change", args=[rank.result_id]),
    }


def _links(shown: dict, user) -> dict:
    run, pk = shown["run"], shown["campaign"].pk
    may_see_runs = user.has_perm("crm.view_campaignrun")
    drafts = f"{reverse('admin:outreach_draft_changelist')}?{shown['drafts_query']}"
    return {
        "run": reverse("admin:crm_campaignrun_change", args=[run.pk])
        if run and may_see_runs
        else None,
        "runs": reverse("admin:crm_campaignrun_changelist") if may_see_runs else None,
        "drafts": drafts if run and may_see_drafts(user) else None,
        "campaign": reverse("admin:crm_campaign_change", args=[pk]),
        "launch_plan": reverse("admin:campaign_launch_plan", args=[pk]),
        "refresh": reverse("admin:campaign_refresh", args=[pk])
        if user.has_perms(REFRESH)
        else None,
    }


def _engine(card: dict) -> dict:
    return {
        "title": card["title"],
        "url": card["url"],
        "facts": [{"label": label, "count": count} for label, count in card["facts"]],
        "links": [{"label": label, "url": url} for label, url in card["links"]],
    }
