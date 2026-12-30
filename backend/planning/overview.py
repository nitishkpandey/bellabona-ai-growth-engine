"""Where each campaign and engine stands. Counts and company names only, never people."""

import json
from dataclasses import dataclass
from urllib.parse import urlencode
from uuid import uuid4

from django.conf import settings
from django.db.models import Count, QuerySet
from django.urls import reverse

from creative.models import CreativeVersion
from crm.coverage import same_place
from crm.examples import has_research, without_examples
from crm.models import Campaign, CampaignRun, DataClass, ScoreResult
from crm.safety import EXAMPLE
from discovery.models import ResearchRank
from engines.inbound_engine.followup import open_tasks
from engines.inbound_engine.lead_capture import current_leads
from outreach.models import Draft, SimulatedBooking, VoiceCall

from .economics import Model, PlanProblem
from .report import ASSUMPTIONS, market_for

TOP = 10
CAMPAIGN_TABLES = ("crm.view_campaign", "crm.view_scoreresult", "discovery.view_researchrank")
REFRESH = (*CAMPAIGN_TABLES, "crm.change_campaign", "outreach.view_draft", "outreach.add_draft")


@dataclass(frozen=True)
class Summary:
    """The saved run that belongs to a campaign as it is now, and its numbers."""

    campaign: Campaign
    run: CampaignRun | None  # None if this city and persona were never ranked.
    ordered: CampaignRun | None  # The latest run with a research order. It can be an earlier one.
    companies: int
    ready: int
    not_ready: int  # Offices in the same order as the ready ones.
    listed: int  # Rows of the CSV of that run.
    drafts: int  # Those of the run whose order is shown.
    drafted: int  # The employers they are for.
    qualified: int


def may_see_campaigns(user) -> bool:
    return user.has_perms(CAMPAIGN_TABLES)


def visible_campaigns(user) -> list[Campaign]:
    return list(Campaign.objects.all()) if may_see_campaigns(user) else []


def may_see_drafts(user) -> bool:
    return user.has_perm("outreach.view_draft")


def overview(user) -> dict:
    """Only what this person may also open in the tables below."""
    return {
        "campaigns": [
            {**panel(campaign), "request": uuid4()} for campaign in visible_campaigns(user)
        ],
        "may_see_drafts": may_see_drafts(user),
        "may_refresh": user.has_perms(REFRESH),
        "cards": engine_cards(user),
    }


def engine_cards(user, drafts_of: CampaignRun | None = None) -> list[dict]:
    """With a run, only its drafts are counted, because the dashboard opens that run."""
    cards = _outreach(user, drafts_of), _creative(user), _inbound(user)
    return [card for card in cards if card]


def is_invented(run: CampaignRun) -> bool:
    """Whether the employers of this run are examples."""
    return run.results.filter(site_ref__startswith=EXAMPLE).exists()


def summarise(campaign: Campaign) -> Summary:
    """For the start page and for the API. It only reads."""
    runs = CampaignRun.objects.filter(
        campaign=campaign, data_class=DataClass.RESEARCH, settings__persona=campaign.persona
    )
    runs = without_examples(runs, "results__site_ref")
    ours = [run.pk for run in runs if same_place(run.settings["city"], campaign.city)]
    run = runs.filter(pk__in=ours).first()
    # A later plain scoring run has no research order. Then the last order still helps.
    ordered = runs.filter(pk__in=ours, research_ranks__isnull=False).first()
    return Summary(
        campaign=campaign,
        run=run,
        ordered=ordered,
        companies=_companies(run.results.all()) if run else 0,
        ready=ResearchRank.objects.filter(run=ordered, group="ready").count(),
        not_ready=ResearchRank.objects.filter(run=ordered).exclude(group="ready").count(),
        listed=(ordered or run).results.count() if run else 0,
        drafts=Draft.objects.filter(used_in__run=ordered or run).count() if run else 0,
        drafted=(ordered or run).results.filter(used_drafts__isnull=False).distinct().count()
        if run
        else 0,
        qualified=_companies(run.results.filter(qualified=True)) if run else 0,
    )


def panel(campaign: Campaign) -> dict:
    """One campaign with its employers, for the start page and the API."""
    summary = summarise(campaign)
    run, ordered = summary.run, summary.ordered
    ranks: QuerySet[ResearchRank] = ResearchRank.objects.filter(run=ordered)
    return {
        "campaign": campaign,
        "run": run,
        "changed": bool(run) and run.settings | {"version": ""} != _settings(campaign),
        "ordered": ordered,
        "order_from": ordered if ordered != run else None,
        "research": has_research(),
        "companies": summary.companies,
        "qualified": summary.qualified,
        "ready": summary.ready,
        "top": ranks.filter(group="ready").select_related("result__site")[:TOP],
        "open": ranks.exclude(group="ready").select_related("result__site")[:TOP],
        "not_ready": summary.not_ready,
        "listed": summary.listed,
        "drafts": summary.drafts,
        "drafted": summary.drafted,
        # The run whose drafts are counted, or a word that no run has.
        "drafts_query": urlencode({"used_in_run": (ordered or run).pk if run else "none"}),
        "forecast": _forecast(campaign.city),
    }


def _settings(campaign: Campaign) -> dict:
    """The campaign as a run would keep it."""
    today = {**campaign.as_settings(), "source_region": campaign.source_region, "version": ""}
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


def _outreach(user, run: CampaignRun | None) -> dict | None:
    if not user.has_perm("outreach.view_draft"):
        return None
    drafts = without_examples(Draft.objects.order_by(), "result__site_ref")
    if run:
        drafts = Draft.objects.order_by().filter(pk__in=Draft.objects.filter(used_in__run=run))
    counts = dict(drafts.values_list("status").annotate(Count("pk")))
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
    ads = CreativeVersion.current()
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
        facts.append(("Open follow-ups", open_tasks(leads).count()))
        tasks = ("Follow-up tasks", reverse("admin:inbound_followuptask_changelist"))
        links.append(tasks)
    return _card("Lunch calculator requests", "inbound_lead", facts, tuple(links))
