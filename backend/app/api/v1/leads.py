"""Saved runs and their employers for the dashboard, as JSON.

GET /api/v1/leads/                      the newest saved runs with what each one produced
GET /api/v1/leads/<run>/                one run and its employers
GET /api/v1/leads/<run>/export/         the same run as CSV
GET /api/v1/leads/<run>/<result>/       one employer with evidence, reasons and missing facts
POST /api/v1/contacts/<contact>/erase/  user=<the "user" of the page>

Every answer also has "user", "name", "sections" and "logout_url", as in campaigns.py. All of it
comes from the saved run, which never changes. Only the numbers of drafts and contacts are those of
today. A value that this person may not see in the admin is null. 401 without a login, 403
without the right to see runs or employers, 404 for a run or employer that does not exist.
"""

import datetime as dt
from urllib.parse import urlencode
from uuid import UUID

from django.contrib.admin.models import DELETION, LogEntry
from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.urls import reverse

from crm.contacts import person_key
from crm.history import with_counts
from crm.language import is_german, t, word
from crm.models import CampaignRun, Contact, DataClass, ScoreResult
from discovery.models import ResearchRank
from engines.lead_engine.export import EXPORT_RIGHTS, SEE_ORDER, file_name, run_to_csv
from engines.outreach_engine.voice import may_practise
from outreach.models import VoiceCall
from outreach.voice_views import may_see_employer, may_talk

from .staff import answers, frame, may, staff_reads, staff_writes, web_link
from .voice import call_facts

NEWEST = 100
TOP = 10
SEE_RUNS = "crm.view_campaignrun"
SEE_EMPLOYERS = "crm.view_scoreresult"
SEE_DRAFTS = "outreach.view_draft"
SEE_CONTACTS = "crm.view_contact"
ERASE = "crm.delete_contact"
SEE_CALLS = "outreach.view_voicecall"
FACTORS = {
    "local_size": "Size of the office",
    "lunch_gap": "Lunch gap",
    "attendance": "Office days",
    "signals": "Buying signals",
    "buyer": "Known buyer",
    "delivery": "Delivery",
}


@staff_reads(SEE_RUNS)
def runs(request: HttpRequest) -> JsonResponse:
    saved = with_counts(CampaignRun.objects.all())
    return JsonResponse(
        {
            **frame(request.user),
            "total": saved.count(),
            "runs": [_run(run, request.user) for run in saved[:NEWEST]],
        }
    )


@staff_reads(SEE_RUNS, SEE_EMPLOYERS)
def run_detail(request: HttpRequest, run: UUID) -> JsonResponse:
    saved = with_counts(CampaignRun.objects.filter(pk=run)).first()
    if not saved:
        return _missing("This saved run does not exist.")
    may_see_order = may(request.user, SEE_ORDER)
    results = list(saved.results.select_related("research_rank", "site"))
    if may_see_order:
        results.sort(key=_place)
    return JsonResponse(
        {
            **frame(request.user),
            "run": _run(saved, request.user),
            "warning": t(saved.coverage_warning),
            "settings": _settings(saved.settings),
            "employers": [_row(result, may_see_order) for result in results],
            "top": [why(rank) for rank in best_ranks(saved)] if may_see_order else None,
        }
    )


@staff_reads(SEE_RUNS, SEE_EMPLOYERS)
def employer(request: HttpRequest, run: UUID, result: int) -> JsonResponse:
    saved = with_counts(CampaignRun.objects.filter(pk=run)).first()
    found = ScoreResult.objects.filter(pk=result, run=run).select_related("research_rank").first()
    if not saved or not found:
        return _missing("This run has no such employer.")
    user = request.user
    may_see_order = may(user, SEE_ORDER)
    return JsonResponse(
        {
            **frame(user),
            "may_erase": may(user, SEE_CONTACTS) and may(user, ERASE),
            "run": _run(saved, user),
            "employer": {
                **_row(found, may_see_order),
                "industry": t(found.industry),
                "site_staff": found.site_staff,
                "canteen": found.canteen,
                "eligibility": found.eligibility,
                "eligibility_reasons": [t(reason) for reason in found.eligibility_reasons],
                "score": float(found.score),
                "factors": [
                    {
                        "factor": t(factor["factor"]),
                        "points": factor["points"],
                        "max": factor["max"],
                        "reason": t(factor["reason"]),
                    }
                    for factor in found.factors
                ],
                "evidence": [_evidence(item) for item in found.evidence],
                "research": _research(found) if may_see_order else None,
                "drafts": found.site.results.filter(
                    drafts__persona=saved.settings["persona"]
                ).count()
                if may(user, SEE_DRAFTS)
                else None,
                "contacts": [_contact(row) for row in found.site.company.contacts.all()]
                if may(user, SEE_CONTACTS)
                else None,
                "practice": _practice(found, saved, user),
                "links": _employer_links(found, saved, user),
            },
        }
    )


@staff_reads(*EXPORT_RIGHTS)
def export(request: HttpRequest, run: UUID) -> HttpResponse:
    """The run as a table for a spreadsheet. It names contacts, so not everybody may."""
    found = CampaignRun.objects.filter(pk=run).first()
    if not found:
        return _missing("This saved run does not exist.")
    text = run_to_csv(found, with_order=may(request.user, SEE_ORDER))
    answer = HttpResponse(text, content_type="text/csv; charset=utf-8")
    answer["Content-Disposition"] = f'attachment; filename="{file_name(found)}"'
    return answer


@staff_writes(SEE_CONTACTS, ERASE)
def erase_contact(request: HttpRequest, contact: int) -> JsonResponse:
    """Deletes the person. Only a fingerprint stays, so that no later research restores them."""
    with transaction.atomic():
        found = Contact.objects.filter(pk=contact).first()
        if not found:
            return _missing("This contact does not exist any more.")
        # The same person may be on file with another role or spelling.
        person = person_key(found.name)
        rows = [row for row in found.company.contacts.all() if person_key(row.name) == person]
        LogEntry.objects.log_actions(
            str(request.user.pk),
            Contact.objects.filter(pk__in=[row.pk for row in rows]),
            DELETION,
            "Erased on the dashboard",
        )
        for row in rows:
            row.delete()
    return JsonResponse({"status": "erased"})


def _missing(text: str) -> JsonResponse:
    return JsonResponse({"error": t(text)}, status=404)


def _contact(row: Contact) -> dict:
    return {
        "id": row.pk,
        "name": row.name,
        "role": row.role,
        "confirmed": row.lunch_authority == Contact.Authority.CONFIRMED,
        "source": web_link(row.source_url),
        "checked_on": row.checked_on.isoformat(),
    }


def _settings(used: dict) -> list[dict]:
    """What the run was made with, in words."""
    most = used.get("max_employees_at_site")
    least = used.get("min_employees_at_site")
    staff = f"{least} to {most}" if most else f"at least {least}"
    rows = [
        ("City", used["city"]),
        ("Region", used.get("region", "")),
        ("Persona", used["persona"]),
        ("Employees at the office", t(staff)),
        ("Industries", ", ".join(t(name) for name in used.get("industries", []))),
        ("Buying signals", ", ".join(t(n.replace("_", " ")) for n in used.get("signal_types", []))),
    ]
    return [{"name": t(name), "value": value} for name, value in rows if value]


def _rank(result: ScoreResult) -> ResearchRank | None:
    return getattr(result, "research_rank", None)


def _run(run, user) -> dict:
    """`run` comes from with_counts."""
    employers, order = may(user, SEE_EMPLOYERS), may(user, SEE_ORDER)
    drafts = may(user, SEE_DRAFTS)
    invented = run.invented or run.data_class == DataClass.SYNTHETIC
    return {
        "id": str(run.pk),
        "city": run.settings["city"],
        "persona": run.settings["persona"],
        "campaign": run.campaign_id,
        "saved_at": run.created_at.isoformat(),
        "synthetic": invented if employers else None,
        "ranked": run.ranked if order else None,
        "companies": run.employer_count if employers else None,
        "ready": run.ready_count if order else None,
        "qualified": run.qualified_count if employers else None,
        "drafts": run.draft_count if drafts else None,
        "approved": run.approved_count if drafts else None,
        "links": {
            "drafts": f"{reverse('dashboard-outreach')}?run={run.pk}" if drafts else None,
            "export": reverse("api-run-export", args=[run.pk])
            if user.has_perms(EXPORT_RIGHTS)
            else None,
        },
    }


def _row(result: ScoreResult, may_see_order: bool) -> dict:
    rank = _rank(result) if may_see_order else None
    return {
        "id": result.pk,
        "name": result.company_name,
        "address": ", ".join(part for part in (result.address, result.city) if part),
        "state": rank.group if rank else None,
        "missing": t(rank.missing) if rank else None,
        "qualified": result.qualified,
    }


def best_ranks(run: CampaignRun) -> list[ResearchRank]:
    """The first ten of the saved order. An office that was ruled out has no place among them."""
    ranks = (
        ResearchRank.objects.filter(run=run)
        .exclude(group="rejected")
        .select_related("result__site")
    )
    return list(ranks.order_by("rank")[:TOP])


# Saved runs keep their words. The page can still say it more simply.
SIMPLER = {"the address stands on a source page": "the address has a source"}
# What a person still has to find out, in a few words. A gap that is not here says that a number
# on file is an estimate, which the page says once for all.
FIND_OUT = {
    "canteen and lunch situation unknown": "canteen",
    "the company has a canteen, but not known whether here": "canteen here (the company has one)",
    "a canteen is documented here": "has a canteen here",
    "sources disagree on a canteen here": "canteen (sources disagree)",
    "no current buying signal": "buying signal",
    "nobody known who is responsible as {persona}": "contact: {persona}",
    "office days unknown": "office days",
    "few office days are documented": "few office days",
    "sources disagree on office days": "office days (sources disagree)",
    "number of staff at this office unknown": "number of staff",
    "the number of staff here is not proven": "number of staff",
    "the address stands on no source page": "address",
    "this office will close: {day}": "closes: {day}",
}


def find_out(rank: ResearchRank) -> list[str]:
    gaps = rank.why.get("gaps", [])
    found = [
        _sentence({**gap, "text": FIND_OUT[gap["text"]]}) for gap in gaps if gap["text"] in FIND_OUT
    ]
    # It keeps an employer from being ready, but costs no points, so no gap names it.
    return [t("industry"), *found] if gaps and "industry" in rank.missing.split("; ") else found


def why(rank: ResearchRank) -> dict:
    """Only what was saved with the run. Runs from before that have no facts and no gap."""
    facts, gaps = rank.why.get("facts", []), rank.why.get("gaps", [])
    return {
        "id": rank.result_id,
        "rank": rank.rank,
        "name": rank.result.company_name,
        "state": rank.group,
        "points": float(rank.points),
        "tied": rank.tied,
        "facts": [
            {
                "factor": t(FACTORS[fact["factor"]]),
                "points": fact["points"],
                "max": fact["max"],
                "text": _sentence(fact),
                "source": web_link(fact["source"]),
                "date": fact["date"] or None,
            }
            # The two that earned most. A current buying signal is never left out.
            for number, fact in enumerate(facts)
            if number < 2 or fact["factor"] == "signals"
        ],
        "gap": _sentence(gaps[0]) if gaps else None,
        # A missing buyer and a missing signal are always named, whatever weighs most.
        "also": [_sentence(gap) for gap in gaps[1:] if gap["factor"] in _always_named(rank)],
    }


def _always_named(rank: ResearchRank) -> set[str]:
    signal = any(fact["factor"] == "signals" for fact in rank.why["facts"])
    return {
        *(() if rank.persona_contact else ("buyer",)),
        *(() if signal else ("signals",)),
    }


def _sentence(saved: dict) -> str:
    """A role stays as the source has it. A date and a kind of signal are ours."""
    values = dict(saved["values"])
    for name in {"date", "day", "kind"} & set(values):
        values[name] = _day(values[name]) or t(values[name].replace("_", " "))
    text: str = saved["text"]
    return t(SIMPLER.get(text, text), **values)


def _day(value: str) -> str | None:
    """2026-12-20 as people write it. The German texts have their own form for it."""
    try:
        date = dt.date.fromisoformat(value)
    except ValueError:
        return None
    return t(value) if is_german() else f"{date.day} {date:%B %Y}"


def _place(result: ScoreResult) -> tuple[bool, int]:
    """By research order. An office that was only scored, not ranked, comes after all others."""
    rank = _rank(result)
    return (rank is None, rank.rank if rank else result.rank)


def _research(result: ScoreResult) -> dict | None:
    rank = _rank(result)
    return rank and {
        "rank": rank.rank,
        "points": float(rank.points),
        "tied": rank.tied,
        "checks": answers(rank.fit),
        "fit": t(rank.fit),
        "evidence": t(rank.evidence_quality),
        "reasons": t(rank.reasons),
    }


def _evidence(item: dict) -> dict:
    return {
        "field": t(item["field"].replace("_", " ")),
        "value": word(item["value"]),
        "scope": t(item["scope"]),
        "elsewhere": item["scope"] != "site",
        "confidence": t(item["confidence"]),
        "source": web_link(item["source_url"]),
        "checked_on": item.get("checked_on"),
        "event_date": item.get("event_date"),
    }


def _practice(result: ScoreResult, run: CampaignRun, user) -> dict | None:
    """Simulated calls that prepare for this office, from any run, and where to start one."""
    if not (may(user, SEE_CALLS) and may_see_employer(user)):
        return None
    calls = VoiceCall.objects.filter(practises__site=result.site_id)
    address = reverse("admin:outreach_voicecall_simulate", args=[run.campaign_id])
    return {
        "start": address if may_talk(user) and may_practise(result) else None,
        "calls": [
            call_facts(call, user)
            for call in calls.select_related("site__company", "booking", "practises")[:TOP]
        ],
    }


def _employer_links(result: ScoreResult, run: CampaignRun, user) -> dict:
    drafts = urlencode({"employer": result.site_id, "persona": run.settings["persona"]})
    return {
        "drafts": f"{reverse('dashboard-outreach')}?{drafts}" if may(user, SEE_DRAFTS) else None,
    }
