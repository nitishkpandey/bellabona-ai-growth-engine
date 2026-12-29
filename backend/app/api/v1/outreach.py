"""Message drafts for the dashboard, and their review. Nothing here can send.

GET  /api/v1/outreach/                  drafts as sequences, one per employer and persona
GET  /api/v1/outreach/<draft>/          one draft with its sources and the rest of its sequence
POST /api/v1/outreach/<draft>/text/     subject, body, seen and user as below
POST /api/v1/outreach/<draft>/review/   decision=approve or reject, seen=<the draft's "seen">,
                                        user=<the "user" of the page>

The list can be narrowed with ?campaign= ?city= ?persona= ?run= and ?employer= (the number of
its office). A review needs a CSRF token and the rights to change and to review drafts. It is
refused with 409 if the text changed since "seen", because a decision only counts for the text
that was on screen, or if another account is signed in than the page shows. Other answers:
401 without a login, 403 without the right, 404 if there is no such draft or the address makes
no sense.
"""

import re
from itertools import groupby
from uuid import UUID

from django.contrib.admin.models import CHANGE, LogEntry
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from crm.coverage import same_place
from crm.language import t, word
from crm.models import CampaignRun, Evidence
from crm.safety import EXAMPLE
from engines.outreach_engine.approval import review_shown_text
from engines.outreach_engine.personalisation import fact_status
from outreach.admin import DraftForm
from outreach.models import Draft

from .staff import frame, may, shown_name, staff_reads, staff_writes, web_link

MOST = 100  # Employers on one page.
BIGGEST_ID = 2**63 - 1
SEE_DRAFTS = "outreach.view_draft"
# The same rights as for the buttons in the admin.
EDIT = (SEE_DRAFTS, "outreach.change_draft")
REVIEW = (SEE_DRAFTS, "outreach.change_draft", "outreach.review_draft")
DECISIONS = {"approve": True, "reject": False}


@staff_reads(SEE_DRAFTS)
def drafts(request: HttpRequest) -> JsonResponse:
    try:
        found = _narrowed(request)
    except ValueError:
        return JsonResponse({"error": t("This address makes no sense.")}, status=404)
    rows = found.select_related("result__run", "result__research_rank").order_by(
        "-result__run__created_at", "result__rank", "result", "persona", "step", "channel"
    )
    sequences = [list(group) for _, group in groupby(rows, lambda d: (d.result.pk, d.persona))]
    return JsonResponse(
        {
            **frame(request.user),
            "total": len(sequences),
            "sequences": [_sequence(group) for group in sequences[:MOST]],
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
    others = Draft.objects.filter(result=found.result, persona=found.persona)
    may_open_run = may(request.user, "crm.view_campaignrun")
    may_open_result = may_open_run and may(request.user, "crm.view_scoreresult")
    run = found.result.run
    return JsonResponse(
        {
            **frame(request.user),
            "may_review": all(may(request.user, name) for name in REVIEW),
            "may_edit": all(may(request.user, name) for name in EDIT),
            "sequence": [_short(item) for item in sorted(others, key=_day)],
            "draft": {
                **_short(found),
                "body": found.body,
                "seen": found.updated_at.isoformat(),
                "employer": found.result.company_name,
                "site": found.result.site_id,
                "city": run.settings["city"],
                "persona": found.persona,
                "preview": found.is_internal_preview,
                "to_role": _is_to_role(found),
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
    """ValueError for a number or run that cannot exist."""
    asked, found = request.GET, Draft.objects.all()
    if campaign := asked.get("campaign"):
        found = found.filter(result__run__campaign=_number(campaign))
    if run := asked.get("run"):
        found = found.filter(result__run=UUID(run))
    if persona := asked.get("persona"):
        found = found.filter(persona=persona)
    if employer := asked.get("employer"):
        found = found.filter(result__site=_number(employer))
    if city := asked.get("city"):
        runs = CampaignRun.objects.filter(results__drafts__isnull=False).distinct()
        here = [item.pk for item in runs if same_place(item.settings["city"], city)]
        found = found.filter(result__run__in=here)
    return found


def _number(text: str) -> int:
    number = int(text)
    if abs(number) > BIGGEST_ID:  # The database cannot even compare it.
        raise ValueError(text)
    return number


def _is_invented(draft: Draft) -> bool:
    return draft.result.site_ref.startswith(EXAMPLE)


def _is_to_role(draft: Draft) -> bool:
    """Nobody with this role is known at the company, so somebody has to find the person first."""
    rank = getattr(draft.result, "research_rank", None)
    return bool(rank and not rank.persona_contact)


def _day(draft: Draft) -> tuple[int, int, str]:
    """The order in which a person would send them: "Tag 10" comes before "Tag 12"."""
    day = re.search(r"\d+", draft.timing)
    return (int(day.group()) if day else 0, draft.step, draft.channel)


def _short(draft: Draft) -> dict:
    return {
        "id": draft.pk,
        "channel": draft.channel,
        "step": draft.step,
        "timing": draft.timing,
        "subject": draft.subject,
        "status": draft.status,
    }


def _sequence(group: list[Draft]) -> dict:
    first = group[0]
    return {
        "employer": first.result.company_name,
        "city": first.result.run.settings["city"],
        "persona": first.persona,
        "preview": first.is_internal_preview,
        "to_role": _is_to_role(first),
        "synthetic": _is_invented(first),
        "drafts": [_short(draft) for draft in sorted(group, key=_day)],
    }


def _source(fact: dict) -> dict:
    return {
        "field": t(fact["field"]),
        # The words of a source stay as they are. Without a source it is our own sentence.
        "value": word(fact["value"]) if fact.get("source_url") else t(fact["value"]),
        "certainty": t(fact_status(fact) if "confidence" in fact else "stated in the source"),
        "verified": fact.get("confidence") == Evidence.Confidence.VERIFIED
        or not (fact.get("confidence") or fact.get("source_url")),  # From the brief.
        "source": web_link(fact.get("source_url", "")),
        # A run is saved with its long number, which tells a person nothing.
        "note": t(re.sub(r"^run [0-9a-f-]{36}$", "the saved run", fact.get("source", ""))),
    }
