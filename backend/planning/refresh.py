"""Follow a changed campaign: rank the research on file again and draft for its persona.

Nothing is read from the internet and nothing is sent. Earlier runs stay as they were.
"""

import json
from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import BadRequest, ValidationError
from django.db import transaction
from django.utils import timezone

from crm.coverage import coverage_warning
from crm.models import Campaign, CampaignRun, DataClass
from engines.lead_engine import shortlist
from engines.lead_engine.research import facts_on_file, save_research
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine.sequences import Batch, create_sequences


@dataclass
class Refreshed:
    run: CampaignRun
    batch: Batch | None = None  # None if no draft was possible. The problem says why.
    problem: str = ""
    repeated: bool = False  # This request had made its run before. Nothing is new.


@transaction.atomic
def refresh(campaign: Campaign, run_id: UUID | None = None) -> Refreshed:
    """A new run for the campaign as it is now, with drafts for employers that fit it.

    Drafts for unverified employers are internal previews. Each says so, and nothing can send.

    A second click or a repeated request brings the same `run_id` and gets the first run back.
    Writing transactions wait for each other, so this also holds for two at the same moment.
    """
    if run_id and (made := CampaignRun.objects.filter(pk=run_id).first()):
        if made.campaign_id != campaign.pk:
            raise BadRequest("This request belongs to another campaign.")
        return Refreshed(made, repeated=True)
    campaign = Campaign.objects.get(pk=campaign.pk)  # One state for the ranking and the run.
    if coverage_warning(campaign):
        # Keeps the warning, without results.
        run = run_campaign(campaign, DataClass.RESEARCH, run_id=run_id)
        return Refreshed(run, problem=run.coverage_warning)
    today = timezone.localdate()
    criteria = json.loads(shortlist.CRITERIA.read_text(encoding="utf-8"))
    raw = facts_on_file(campaign)
    facts, _ = shortlist.parse_usable(raw, {row["site_id"] for row in raw})
    rows = shortlist.build_shortlist(campaign, facts, criteria, today)
    run = save_research(campaign, {}, rows, today, run_id).run
    if not run.results.exists():
        return Refreshed(run, problem=run.coverage_warning)
    try:
        everyone = run.results.count()  # No limit: each employer that is ready gets its drafts.
        return Refreshed(run, create_sequences(run, everyone, include_unverified=True))
    except ValidationError as error:
        return Refreshed(run, problem="; ".join(error.messages))
