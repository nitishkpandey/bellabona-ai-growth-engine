"""Where each campaign and engine stands. Counts and company names only, never people."""

import json
from collections import Counter
from urllib.parse import urlencode

from django.conf import settings
from django.db.models import Count, QuerySet
from django.urls import reverse

from creative.models import CreativeVersion
from crm.coverage import same_place
from crm.models import Campaign, CampaignRun, DataClass, ScoreResult
from discovery.models import ResearchRank
from inbound.models import FollowUpTask
from inbound.services import current_leads
from outreach.models import Draft, SimulatedBooking, VoiceCall

from .economics import Model, PlanProblem
from .report import ASSUMPTIONS, market_for

TOP = 10
CAMPAIGN_TABLES = ("crm.view_campaign", "crm.view_scoreresult", "discovery.view_researchrank")
REFRESH = (*CAMPAIGN_TABLES, "crm.change_campaign", "outreach.view_draft", "outreach.add_draft")


def overview(user) -> dict:
    """Only what this person may also open in the tables below."""
    campaigns = Campaign.objects.all() if user.has_perms(CAMPAIGN_TABLES) else []
    return {
        "campaigns": [_campaign(campaign) for campaign in campaigns],
        "may_see_drafts": user.has_perm("outreach.view_draft"),
        "may_refresh": user.has_perms(REFRESH),
        "cards": [card for card in (_outreach(user), _creative(user), _inbound(user)) if card],
    }


def _campaign(campaign: Campaign) -> dict:
    runs = CampaignRun.objects.filter(
        campaign=campaign, data_class=DataClass.RESEARCH, settings__persona=campaign.persona
    )
    ours = [run.pk for run in runs if same_place(run.settings["city"], campaign.city)]
    run = runs.filter(pk__in=ours).first()
    # A later plain scoring run has no research order. Then the last order still helps.
    ordered = runs.filter(pk__in=ours, research_ranks__isnull=False).first()
    ranks: QuerySet[ResearchRank] = ResearchRank.objects.filter(run=ordered)
    groups = Counter(ranks.values_list("group", flat=True))
    return {
        "campaign": campaign,
        "run": run,
        "changed": bool(run) and run.settings != _settings(campaign),
        "order_from": ordered if ordered != run else None,
        "companies": _companies(run.results.all()) if run else 0,
        "qualified": _companies(run.results.filter(qualified=True)) if run else 0,
        "ready": groups["ready"],
        "top": ranks.filter(group="ready").select_related("result")[:TOP],
        "open": ranks.exclude(group="ready").select_related("result")[:TOP],
        "drafts": Draft.objects.filter(result__run__in=ours, persona=campaign.persona).count(),
        "drafts_query": urlencode(
            {
                "persona": campaign.persona,
                "run_city": campaign.city,
                "result__run__campaign__id__exact": campaign.pk,
            }
        ),
        "forecast": _forecast(campaign.city),
    }


def _settings(campaign: Campaign) -> dict:
    """The campaign as a run would keep it."""
    today = {**campaign.as_settings(), "source_region": campaign.source_region}
    return json.loads(json.dumps(today))


def _companies(results: QuerySet[ScoreResult]) -> int:
    """A company with several offices is one lead, as in the launch plan."""
    return results.values("site__company").distinct().count()


def _forecast(city: str) -> dict | None:
    """The base case, or None without research in this city: another city's is never shown."""
    assumptions = json.loads(ASSUMPTIONS.read_text(encoding="utf-8"))
    if not any(same_place(market["city"], city) for market in assumptions["markets"]):
        return None
    try:
        model = Model(assumptions, market_for(city, assumptions))
        base = model.forecast("base")
    except (KeyError, PlanProblem):  # build_launch_plan explains what is wrong with the settings.
        return None
    return {"companies": base.companies, "target": model.target, "spend": base.costs.total()}


def _card(title: str, page: str, facts: list[tuple[str, int]], links: tuple = ()) -> dict:
    url = reverse(f"admin:{page}_changelist")
    return {"title": title, "url": url, "facts": facts, "links": links}


def _outreach(user) -> dict | None:
    if not user.has_perm("outreach.view_draft"):
        return None
    counts = dict(Draft.objects.order_by().values_list("status").annotate(Count("pk")))
    facts = [(str(status.label), counts.get(status.value, 0)) for status in Draft.Status]
    links = []
    if user.has_perm("outreach.view_voicecall"):
        links.append(("Simulated voice calls", reverse("admin:outreach_voicecall_changelist")))
        facts.append(("Simulated calls", VoiceCall.objects.count()))
    if user.has_perm("outreach.view_simulatedbooking"):
        facts.append(("Simulated bookings", SimulatedBooking.objects.count()))
    return _card("Outreach drafts", "outreach_draft", facts, tuple(links))


def _creative(user) -> dict | None:
    if not user.has_perm("creative.view_creativeversion"):
        return None
    ads = CreativeVersion.objects
    released = ads.filter(release__isnull=False).count()
    facts = [("Needs review", ads.count() - released), ("Released by a person", released)]
    return _card("Ads", "creative_creativeversion", facts)


def _inbound(user) -> dict | None:
    if not user.has_perm("inbound.view_lead"):
        return None
    leads = current_leads()
    facts = [("Test requests", leads.count())]
    links = [("Open the calculator page", settings.FORM_URL)] if settings.FORM_URL else []
    if user.has_perm("inbound.view_followuptask"):
        waiting = FollowUpTask.objects.filter(lead__in=leads, status=FollowUpTask.Status.OPEN)
        facts.append(("Open follow-ups", waiting.count()))
        tasks = ("Follow-up tasks", reverse("admin:inbound_followuptask_changelist"))
        links.append(tasks)
    return _card("Lunch calculator requests", "inbound_lead", facts, tuple(links))
