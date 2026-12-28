"""Follow a changed campaign: rank the research on file again and draft for its persona.

Nothing is read from the internet and nothing is sent. Earlier runs stay as they were.
"""

import json
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from crm.coverage import coverage_warning
from crm.models import Campaign, CampaignRun, DataClass
from crm.safety import is_working_database
from crm.services import run_campaign
from discovery import shortlist
from discovery.management.commands.rank_research import CRITERIA
from discovery.research import facts_on_file, save_research
from outreach.sequences import Batch, create_sequences

EMPLOYERS = 10


@dataclass
class Refreshed:
    run: CampaignRun
    batch: Batch | None = None  # None if no draft was possible. The problem says why.
    problem: str = ""


@transaction.atomic
def refresh(campaign: Campaign, previews: bool | None = None) -> Refreshed:
    """A new run for the campaign as it is now, with drafts for employers that fit it.

    Drafts for unverified employers need the demo's setting, and never enter the working CRM.
    """
    campaign = Campaign.objects.get(pk=campaign.pk)  # One state for the ranking and the run.
    allowed = settings.ALLOW_PREVIEWS if previews is None else previews
    if coverage_warning(campaign):
        run = run_campaign(campaign, DataClass.RESEARCH)  # Keeps the warning, without results.
        return Refreshed(run, problem=run.coverage_warning)
    today = timezone.localdate()
    criteria = json.loads(CRITERIA.read_text(encoding="utf-8"))
    raw = facts_on_file(campaign)
    facts, _ = shortlist.parse_usable(raw, {row["site_id"] for row in raw})
    rows = shortlist.build_shortlist(campaign, facts, criteria, today)
    run = save_research(campaign, {}, rows, today).run
    if not run.results.exists():
        return Refreshed(run, problem=run.coverage_warning)
    try:
        unverified = allowed and not is_working_database()
        return Refreshed(run, create_sequences(run, EMPLOYERS, unverified))
    except ValidationError as error:
        return Refreshed(run, problem="; ".join(error.messages))
