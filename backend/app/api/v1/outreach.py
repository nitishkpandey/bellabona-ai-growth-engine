"""Message drafts for the dashboard, and their review. Nothing here can send.

GET  /api/v1/outreach/                  drafts as sequences, one per employer and persona
GET  /api/v1/outreach/<draft>/          one draft with its sources and the rest of its sequence
POST /api/v1/outreach/<draft>/text/     subject, body, seen and user as below
POST /api/v1/outreach/<draft>/review/   decision=approve or reject, seen=<the draft's "seen">,
                                        user=<the "user" of the page>

The list can be narrowed with ?campaign= ?city= ?persona= ?run= and ?employer= (the number of
its office). With ?run= it holds all drafts that this run used, in its saved order with "rank",
and "without_drafts" says why one of its first ten has none. "choices" then names the newest run
with drafts for each persona in the same city. ?run=newest is the newest run with drafts for the
city and persona of the campaign. If its city has none, "instead_of" names that city.

A review needs a CSRF token and the rights to change and to review drafts. It is refused with 409
if the text changed since "seen", because a decision only counts for the text that was on screen,
or if another account is signed in than the page shows. "greeting" is the name for the first line.
It is read live, so that no saved text holds a name. "next" is the next open message of the run.
On an English page, "translation" and
"english" help to read the German text. Only the German text is reviewed.

Other answers: 401 without a login, 403 without the right, 404 if there is no such draft or the
address makes no sense.
"""

import re
from itertools import groupby
from textwrap import shorten
from uuid import UUID

from django.contrib.admin.models import CHANGE, LogEntry
from django.db import transaction
from django.db.models import F, QuerySet
from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from crm.coverage import same_place
from crm.examples import without_examples
from crm.language import is_german, t, word
from crm.models import Campaign, CampaignRun, Evidence, ScoreResult
from crm.safety import EXAMPLE
from discovery.models import ResearchRank
from engines.lead_engine.export import recipient
from engines.lead_engine.scoring import EXCLUDE
from engines.outreach_engine.approval import review_shown_text
from engines.outreach_engine.personalisation import fact_status, stated_value
from engines.outreach_engine.sequences import in_english, is_same_employer
from outreach.admin import DraftForm
from outreach.models import Draft
from planning.overview import may_see_campaigns

from .leads import SEE_CONTACTS, best_ranks
from .staff import frame, may, shown_name, staff_reads, staff_writes, web_link

MOST = 100  # Employers on one page.
NEWEST = "newest"
BIGGEST_ID = 2**63 - 1
SEE_DRAFTS = "outreach.view_draft"
# The same rights as for the buttons in the admin.
EDIT = (SEE_DRAFTS, "outreach.change_draft")
REVIEW = (SEE_DRAFTS, "outreach.change_draft", "outreach.review_draft")
SEE_ORDER = ("discovery.view_researchrank", "crm.view_scoreresult")
DECISIONS = {"approve": True, "reject": False}


@staff_reads(SEE_DRAFTS)
def drafts(request: HttpRequest) -> JsonResponse:
    try:
        found, run = _narrowed(request), _run(request)
    except ValueError:
        return JsonResponse({"error": t("This address makes no sense.")}, status=404)
    # One pair per draft and saved result. Without a run, a draft belongs to its first result.
    uses = Draft.used_in.through.objects.filter(draft__in=found).select_related(
        "draft__result", "scoreresult__run", "scoreresult__research_rank"
    )
    chosen = {"scoreresult__run": run} if run else {"scoreresult": F("draft__result")}
    uses = uses.filter(**chosen).order_by(
        "-scoreresult__run__created_at",
        F("scoreresult__research_rank__rank").asc(nulls_last=True),
        "scoreresult__rank",
        "scoreresult",
        "draft__persona",
        "draft__step",
        "draft__channel",
    )
    groups = groupby(uses, lambda use: (use.scoreresult.pk, use.draft.persona))
    sequences = [list(group) for _, group in groups]
    # The places belong to the run. Whoever may not see them gets the drafts all the same.
    ranked = bool(run) and _sees_order(request)
    whole = not any(request.GET.get(name) for name in ("employer", "persona", "city", "campaign"))
    return JsonResponse(
        {
            **frame(request.user),
            "total": len(sequences),
            "sequences": [_sequence(group, ranked) for group in sequences[:MOST]],
            "without_drafts": _without_drafts(run) if run and ranked and whole else [],
            "choices": _choices(run) if run and whole else [],
            "instead_of": _instead_of(run)
            if request.GET.get("run") == NEWEST and may_see_campaigns(request.user)
            else None,
        }
    )


@staff_reads(SEE_DRAFTS)
def draft_detail(request: HttpRequest, draft: int) -> JsonResponse:
    found = (
        Draft.objects.select_related("result__run", "result__research_rank", "reviewed_by")
        .filter(pk=draft)
        .first()
    )
    if not found:
        return _missing()
    latest = found.used_in.select_related("run").order_by("-run__created_at").first()
    latest = latest or found.result
    others = Draft.objects.filter(used_in=latest, persona=found.persona).select_related("result")
    may_open_run = may(request.user, "crm.view_campaignrun")
    may_open_result = may_open_run and may(request.user, "crm.view_scoreresult")
    run, rank = found.result.run, _newest_rank(found)
    person = recipient(rank) if rank and may(request.user, SEE_CONTACTS) else None
    english = in_english(found)
    return JsonResponse(
        {
            **frame(request.user),
            "may_review": all(may(request.user, name) for name in REVIEW),
            "may_edit": all(may(request.user, name) for name in EDIT),
            "sequence": [_short(item) for item in sorted(others, key=_day)],
            "next": _next(found, latest.run, _sees_order(request)),
            "draft": {
                **_short(found),
                "body": found.body,
                "translation": None if is_german() else english,
                "changed": english is None,  # Not, or no longer, the text of the template.
                "seen": found.updated_at.isoformat(),
                "employer": found.result.company_name,
                "site": found.result.site_id,
                "city": run.settings["city"],
                "persona": found.persona,
                "preview": found.is_internal_preview,
                "to_role": bool(rank and not rank.persona_contact),
                "recipient": f"{person['name']}, {person['role']}" if person else None,
                "greeting": person["name"] if person and " / " not in person["name"] else None,
                "verified_buyer": found.has_verified_buyer,
                "synthetic": _is_invented(found),
                "reviewed_by": shown_name(found.reviewed_by) if found.reviewed_by else None,
                "reviewed_at": found.reviewed_at.isoformat() if found.reviewed_at else None,
                "sources": [_source(fact) for fact in found.provenance],
                "links": {
                    "employer": reverse("dashboard-employer", args=[run.pk, found.result.pk])
                    if may_open_result
                    else None,
                },
            },
        }
    )


@staff_writes(*REVIEW)
def review(request: HttpRequest, draft: int) -> JsonResponse:
    decision = DECISIONS.get(request.POST.get("decision", ""))
    with transaction.atomic():
        found = Draft.objects.filter(pk=draft).first()
        if not found:
            return _missing()
        if decision is None:
            return JsonResponse({"error": t("Approve or reject.")}, status=400)
        same = request.POST.get("seen") == found.updated_at.isoformat()
        if not (same and review_shown_text(found, request.user, approve=decision)):
            return JsonResponse(
                {"error": t("This draft was changed. Read the text again.")}, status=409
            )
        LogEntry.objects.log_actions(
            str(request.user.pk),
            Draft.objects.filter(pk=draft),
            CHANGE,
            f"{Draft.Status(found.status).label} on the dashboard",
            single_object=True,
        )
    return JsonResponse({"status": found.status})


@staff_writes(*EDIT)
def change_text(request: HttpRequest, draft: int) -> JsonResponse:
    """Any change of the text withdraws an earlier decision. The model sees to that."""
    with transaction.atomic():
        found = Draft.objects.filter(pk=draft).first()
        if not found:
            return _missing()
        if request.POST.get("seen") != found.updated_at.isoformat():
            error = t("This draft was changed. Read the text again.")
            return JsonResponse({"error": error}, status=409)
        form = DraftForm(request.POST, instance=found)
        if not form.is_valid():
            errors = [str(error) for found in form.errors.values() for error in found]
            return JsonResponse({"error": " ".join(errors)}, status=400)
        form.save()
        LogEntry.objects.log_actions(
            str(request.user.pk),
            Draft.objects.filter(pk=draft),
            CHANGE,
            "Text changed on the dashboard",
            single_object=True,
        )
    return JsonResponse({"status": found.status})


def _missing() -> JsonResponse:
    return JsonResponse({"error": t("This draft does not exist.")}, status=404)


def _narrowed(request: HttpRequest) -> QuerySet[Draft]:
    """ValueError for a number that cannot exist."""
    asked, found = request.GET, Draft.objects.all()
    if campaign := asked.get("campaign"):
        found = found.filter(result__run__campaign=_number(campaign))
    if persona := asked.get("persona"):
        found = found.filter(persona=persona)
    if employer := asked.get("employer"):
        found = found.filter(result__site=_number(employer))
    if city := asked.get("city"):
        runs = CampaignRun.objects.filter(results__drafts__isnull=False).distinct()
        here = [item.pk for item in runs if same_place(item.settings["city"], city)]
        found = found.filter(result__run__in=here)
    one_run = asked.get("run", "") not in ("", NEWEST)
    if not (one_run or asked.get("employer")):  # Old examples stay where they were made.
        found = without_examples(found, "result__site_ref")
    return found


def _run(request: HttpRequest) -> CampaignRun | None:
    """ValueError for a run that does not exist. Leaving it out would show the drafts of all."""
    asked = request.GET.get("run")
    if not asked:
        return None
    if asked == NEWEST:
        return newest_run()
    if run := CampaignRun.objects.filter(pk=UUID(asked)).first():
        return run
    raise ValueError(asked)


def _fits(run: CampaignRun, campaign: Campaign) -> tuple[bool, bool]:
    here = same_place(run.settings["city"], campaign.city)
    return here, here and run.settings["persona"] == campaign.persona


def newest_run() -> CampaignRun | None:
    """The run the page opens with. Best is the city and persona of a campaign, then its city."""
    runs, campaigns = list(_runs_with_drafts()), list(Campaign.objects.all())

    def fit(run: CampaignRun) -> tuple[bool, bool]:
        return max((_fits(run, campaign) for campaign in campaigns), default=(False, False))

    return max(runs, key=fit, default=None)  # Among equals the first, which is the newest.


def _instead_of(run: CampaignRun | None) -> str | None:
    """The city of the campaign, if only another city has drafts."""
    campaign = Campaign.objects.first()
    if not run or not campaign or any(_fits(run, item)[0] for item in Campaign.objects.all()):
        return None
    return campaign.city


def _runs_with_drafts() -> QuerySet[CampaignRun]:
    """The newest first. Runs with invented employers count only while there is nothing else."""
    drafts = without_examples(Draft.objects.all(), "result__site_ref")
    found = CampaignRun.objects.filter(results__used_drafts__in=drafts).distinct()
    return found.order_by("-created_at")


def _choices(shown: CampaignRun) -> list[dict]:
    """The newest run for each persona in the city of this one."""
    newest: dict[str, CampaignRun] = {}
    for run in _runs_with_drafts():
        if same_place(run.settings["city"], shown.settings["city"]):
            newest.setdefault(run.settings["persona"], run)
    return [
        {"persona": persona, "run": str(run.pk), "open": run == shown}
        for persona, run in sorted(newest.items())
    ]


def _without_drafts(run: CampaignRun) -> list[dict]:
    """Employers among the first ten without a draft here. Nobody further down replaces them."""
    drafted = list(ScoreResult.objects.filter(run=run, used_drafts__isnull=False).distinct())
    ids = {result.pk for result in drafted}
    return [
        {
            "rank": rank.rank,
            "employer": rank.result.company_name,
            "reason": _no_draft(rank, drafted),
        }
        for rank in best_ranks(run)
        if rank.result_id not in ids
    ]


def _no_draft(rank: ResearchRank, drafted: list[ScoreResult]) -> str:
    if rank.result.eligibility == EXCLUDE:
        return t("excluded: {reason}", reason=t("; ".join(rank.result.eligibility_reasons)))
    if rank.group != "ready":
        return t("not ready: {missing}", missing=t(rank.missing))
    if any(is_same_employer(rank.result, other) for other in drafted):
        return t("another office of this employer already has drafts")
    return t("no draft is on file for this run")


def _number(text: str) -> int:
    number = int(text)
    if abs(number) > BIGGEST_ID:  # The database cannot even compare it.
        raise ValueError(text)
    return number


def _is_invented(draft: Draft) -> bool:
    return draft.result.site_ref.startswith(EXAMPLE)


def _newest_rank(draft: Draft) -> ResearchRank | None:
    """A draft is used again by later runs, and those know the contacts of today."""
    ranks = ResearchRank.objects.filter(result__used_drafts=draft)
    return ranks.select_related("run", "result__site__company").order_by("-run__created_at").first()


def _sees_order(request: HttpRequest) -> bool:
    return all(may(request.user, name) for name in SEE_ORDER)


def _next(draft: Draft, run: CampaignRun, ranked: bool) -> dict | None:
    """The next open message of the run, company by company as in the list.

    After the last one comes what was skipped before.
    """
    uses = Draft.used_in.through.objects.filter(
        scoreresult__run=run, draft__persona=draft.persona
    ).select_related("draft__result", "scoreresult__research_rank")

    def place(use) -> tuple:
        rank = getattr(use.scoreresult, "research_rank", None)
        office = (rank is None, rank.rank if rank else 0, use.scoreresult.rank, use.scoreresult_id)
        return *office, *_day(use.draft)

    in_order = sorted(uses, key=place)
    here = next((n for n, use in enumerate(in_order) if use.draft_id == draft.pk), -1)
    for use in in_order[here + 1 :] + in_order[: max(here, 0)]:
        if use.draft.status == Draft.Status.PENDING:
            rank = getattr(use.scoreresult, "research_rank", None)
            return {
                "id": use.draft_id,
                "channel": use.draft.channel,
                "step": use.draft.step,
                "employer": use.scoreresult.company_name,
                "rank": rank.rank if rank and ranked else None,
            }
    return None


def _is_to_role(draft: Draft) -> bool:
    """Nobody with this role is known at the company, so somebody has to find the person first."""
    rank = getattr(draft.result, "research_rank", None)
    return bool(rank and not rank.persona_contact)


def _day(draft: Draft) -> tuple[int, int, str]:
    """The order in which a person would send them: "Tag 10" comes before "Tag 12"."""
    day = re.search(r"\d+", draft.timing)
    return (int(day.group()) if day else 0, draft.step, draft.channel)


def _start(body: str) -> str:
    return shorten(body, 120, placeholder="…")


def _short(draft: Draft) -> dict:
    english = None if is_german() else in_english(draft)
    return {
        "id": draft.pk,
        "channel": draft.channel,
        "step": draft.step,
        "timing": draft.timing,
        "subject": draft.subject,
        "begins": "" if draft.subject else _start(draft.body),
        "english": english and (english["subject"] or _start(english["body"])),
        "status": draft.status,
    }


def _sequence(group: list, of_one_run: bool) -> dict:
    result, drafts = group[0].scoreresult, [use.draft for use in group]
    rank = getattr(result, "research_rank", None)
    return {
        "employer": result.company_name,
        "rank": rank.rank if of_one_run and rank else None,
        "city": result.run.settings["city"],
        "persona": drafts[0].persona,
        "preview": not result.qualified,
        "to_role": bool(rank and not rank.persona_contact),
        "synthetic": result.site_ref.startswith(EXAMPLE),
        "drafts": [_short(draft) for draft in sorted(drafts, key=_day)],
    }


def _source(fact: dict) -> dict:
    value = stated_value(fact)
    return {
        "field": t(fact["field"]),
        # The words of a source stay as they are. Without a source it is our own sentence.
        "value": word(value) if fact.get("source_url") else t(value),
        "certainty": t(fact_status(fact) if "confidence" in fact else "stated in the source"),
        "verified": fact.get("confidence") == Evidence.Confidence.VERIFIED
        or not (fact.get("confidence") or fact.get("source_url")),  # From the brief.
        "source": web_link(fact.get("source_url", "")),
        # A run is saved with its long number, which tells a person nothing.
        "note": t(re.sub(r"^run [0-9a-f-]{36}$", "the saved run", fact.get("source", ""))),
    }
