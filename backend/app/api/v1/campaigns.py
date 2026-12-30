"""GET /api/v1/overview/: what the dashboard shows, as JSON. It only reads.

{"user": "founder",
 "sections": [{"key": "overview", "label": "Overview", "url": "/dashboard/"}],   what may be opened
 "logout_url": "/admin/logout/",
 "may_see_campaigns": true,
 "campaigns": [{
    "id": 1, "city": "Musterstadt", "persona": "HR",
    "state": "completed",      or "no_saved_run": nothing was ranked for this city and persona
    "run_id": "29da237e-...",  null without a saved run, and so are the four numbers below
    "research": true,          whether any company is on file, in any city
    "companies": 5,            companies researched
    "ready": 3,                ready for outreach research
    "not_ready": 2,            the other offices in that order
    "listed": 5,               rows of the CSV under "export"
    "drafts": 12,              drafts of the run that gives the order, null for a person who may
                               not open drafts
    "drafted": 2,              the employers these drafts are for, null like "drafts"
    "qualified": 0,            qualified leads
    "saved_at": "2026-12-28T21:14:05+00:00",  null without a saved run
    "synthetic": true,         invented employers, null without a saved run
    "notes": [],               what to know about this run, as sentences
    "employers": [{"id": 7, "name": "...", "rank": 1, "state": "ready", "points": 49, "tied": 1,
                   "facts": [...], "gap": "...", "also": [], as in "top" of a run (leads.py)
                   "fit": "...", "evidence": "...", "missing": "", "url": "/admin/...",
                   "open": ["canteen"]}],   what to find out, in a few words
    "forecast": {"companies": 3, "target": 20, "spend": "..."},  null without a market plan
    "links": {"run": "/dashboard/leads/.../", "runs": ..., "export": ..., "drafts": ...,
              "campaign": ..., "launch_plan": ..., "refresh": ...}
              null where this person or campaign has none
 }],
 "engines": [{"title": "Ads", "url": "/admin/...", "facts": [{"label": "...", "count": 2}],
              "links": [{"label": "...", "url": "..."}]}]}

"ready" comes from the latest run that was ranked by research order. After a plain scoring run
that is an earlier one than "run_id", and then "notes" says so.

A saved run that found nobody is "completed" with zeros. "employers" holds the best ten that are
ready and the next ten that are not. "refresh" takes a POST with a CSRF token. 401 without a
login, 403 for people who are not staff.
"""

from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from crm.language import euros, t
from crm.models import Campaign
from discovery.models import ResearchRank
from engines.lead_engine.export import EXPORT_RIGHTS
from planning.navigation import SECTIONS, section_url
from planning.overview import (
    REFRESH,
    engine_cards,
    is_invented,
    may_see_campaigns,
    may_see_drafts,
    panel,
    visible_campaigns,
)

from .leads import find_out, why
from .outreach import newest_run
from .staff import answers, frame, staff_reads


@staff_reads()
def overview(request: HttpRequest) -> JsonResponse:
    user = request.user
    return JsonResponse(
        {
            **frame(user),
            "may_see_campaigns": may_see_campaigns(user),
            "campaigns": [_campaign(campaign, user) for campaign in visible_campaigns(user)],
            "engines": [
                _engine(card)
                for card in engine_cards(user, newest_run() if may_see_drafts(user) else None)
            ],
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
        "research": shown["research"],
        "companies": shown["companies"] if run else None,
        "ready": shown["ready"] if run else None,
        "not_ready": shown["not_ready"] if run else None,
        "listed": shown["listed"] if run else None,
        "drafts": shown["drafts"] if run and may_see_drafts(user) else None,
        "drafted": shown["drafted"] if run and may_see_drafts(user) else None,
        "qualified": shown["qualified"] if run else None,
        "saved_at": run.created_at.isoformat() if run else None,
        "synthetic": is_invented(run) if run else None,
        "notes": [t(note) for note in _notes(shown)] if run else [],
        "employers": [_employer(rank, user) for rank in ranks],
        "forecast": forecast and {**forecast, "spend": euros(forecast["spend"])},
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
            "This run has no research order. The order comes from an earlier run and its settings."
        )
    if shown["run"].coverage_warning:
        notes.append(shown["run"].coverage_warning)
    return notes


def _employer(rank: ResearchRank, user) -> dict:
    page = None
    if user.has_perm("crm.view_campaignrun"):
        page = reverse("dashboard-employer", args=[rank.run_id, rank.result_id])
    return {
        **why(rank),
        "checks": answers(rank.fit),
        "fit": t(rank.fit),
        "evidence": t(rank.evidence_quality),
        "missing": t(rank.missing),
        "open": find_out(rank),
        "url": page,
    }


def _links(shown: dict, user) -> dict:
    run, pk = shown["run"], shown["campaign"].pk
    may_see_runs = user.has_perm("crm.view_campaignrun")
    campaign = shown["campaign"]
    target = {"campaign": pk, "city": campaign.city, "persona": campaign.persona}
    if run:
        target = {"run": (shown["ordered"] or run).pk}  # The run whose order this page shows.
    drafts = f"{reverse('dashboard-outreach')}?{urlencode(target)}"
    return {
        "run": reverse("dashboard-run", args=[run.pk]) if run and may_see_runs else None,
        "runs": reverse("dashboard-leads") if may_see_runs else None,
        "export": reverse("api-run-export", args=[(shown["ordered"] or run).pk])
        if run and user.has_perms(EXPORT_RIGHTS)
        else None,
        "drafts": drafts if run and may_see_drafts(user) else None,
        "campaign": reverse("dashboard-campaign", args=[pk]),
        "launch_plan": reverse("admin:campaign_launch_plan", args=[pk]),
        "refresh": reverse("admin:campaign_refresh", args=[pk])
        if user.has_perms(REFRESH)
        else None,
    }


def _page(url: str) -> str:
    """The dashboard's own page for an admin list that has moved."""
    moved = {reverse(f"admin:{item.page}"): section_url(item) for item in SECTIONS}
    return moved.get(url, url)


def _engine(card: dict) -> dict:
    return {
        "title": t(card["title"]),
        "url": _page(card["url"]),
        "facts": [{"label": t(label), "count": count} for label, count in card["facts"]],
        "links": [
            {"label": t(label), "url": url}
            for label, url in card["links"]
            if url == settings.FORM_URL
        ],
    }
