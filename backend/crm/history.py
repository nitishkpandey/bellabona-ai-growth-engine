"""Saved runs with what each one produced, for the admin and for the dashboard."""

from django.db.models import Count, Exists, OuterRef, QuerySet, Subquery
from django.db.models.functions import Coalesce

from .models import CampaignRun, ScoreResult
from .safety import EXAMPLE


def _number(rows, of: str) -> Coalesce:
    """How many different values the rows of one run have, counted inside the query."""
    counted = rows.order_by().values("run").annotate(number=Count(of, distinct=True))
    return Coalesce(Subquery(counted.values("number")), 0)


def with_counts(runs: QuerySet[CampaignRun]) -> QuerySet[CampaignRun]:
    """A company with several offices counts once."""
    results = ScoreResult.objects.filter(run=OuterRef("pk"))
    drafts = results.filter(used_drafts__isnull=False)
    return runs.annotate(
        employer_count=_number(results, "site__company"),
        ready_count=_number(results.filter(research_rank__group="ready"), "pk"),
        qualified_count=_number(results.filter(qualified=True), "site__company"),
        draft_count=_number(drafts, "used_drafts"),
        approved_count=_number(drafts.filter(used_drafts__status="approved"), "used_drafts"),
        ranked=Exists(results.filter(research_rank__isnull=False)),
        invented=Exists(results.filter(site_ref__startswith=EXAMPLE)),
    )
