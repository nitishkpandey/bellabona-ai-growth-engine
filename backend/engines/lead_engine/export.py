"""Ranked CSV export that is safe to open in a spreadsheet."""

import csv
import io
import re

from django.utils import timezone
from django.utils.text import slugify

from crm.models import CampaignRun, Contact, ErasedContact
from discovery.models import Candidate, ResearchRank
from engines.lead_engine.decision_makers import bare_role
from engines.lead_engine.verification import is_verified_buyer

# ASCII and full-width characters that make a spreadsheet treat a cell as a formula. Spaces and
# quotes before them are ignored. A semicolon, tab or line break may start a new cell, depending
# on the locale.
_BLANK = r"[\x00-\x20\"\u00a0\u200b\ufeff]*"
_FORMULA = r"[=+\-@＝＋－＠]"
_RISKY_START = re.compile(rf"[\t\r\n]|{_BLANK}{_FORMULA}")
_RISKY_INSIDE = re.compile(rf"([;\t\r\n]{_BLANK})(?={_FORMULA})")


# A ranked CSV names companies, their scores and a contact. The dashboard and the admin both ask
# for all three rights, so neither gives away what the other withholds.
EXPORT_RIGHTS = ("crm.view_campaignrun", "crm.view_scoreresult", "crm.view_contact")
SEE_ORDER = "discovery.view_researchrank"  # Without it, the CSV has the strict score.


def safe_cell(value):
    """Put an apostrophe before risky text, so it is shown rather than calculated."""
    if not isinstance(value, str):
        return value
    if _RISKY_START.match(value):
        return "'" + value[:1] + _RISKY_INSIDE.sub(r"\1'", value[1:])
    return _RISKY_INSIDE.sub(r"\1'", value)


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


def _contact(result) -> dict:
    """Prefer the verified buyer for the persona this run was scored with.

    Contacts are read live, not from the snapshot, so an erased person stays erased.
    """
    persona = result.run.settings["persona"]
    contacts = sorted(
        result.site.company.contacts.all(),
        key=lambda c: (
            not is_verified_buyer(c, persona),
            c.lunch_authority != Contact.Authority.CONFIRMED,
            c.pk,
        ),
    )
    first = contacts[0] if contacts else None
    match = "none"
    if first:
        match = "matched" if is_verified_buyer(first, persona) else "unmatched"
    return {
        "contact_name": first.name if first else "unknown",
        "contact_role": first.role if first else "unknown",
        "contact_lunch_authority": first.lunch_authority if first else "unknown",
        "contact_match": match,
        "contact_source": first.source_url if first else "",
    }


def _row(result) -> dict:
    row = {
        "rank": result.rank,
        "site_id": result.site_ref,
        "company": result.company_name,
        "industry": result.industry or "unknown",
        "city": result.city or "unknown",
        "address": result.address or "unknown",
        "site_staff": "unknown" if result.site_staff is None else result.site_staff,
        "canteen": result.canteen,
        "eligibility": result.eligibility,
        "eligibility_reasons": " | ".join(result.eligibility_reasons),
        "score": result.score,
        "low_priority": yes_no(result.low_priority),
    }
    for factor in result.factors:
        row[f"{factor['factor']}_points"] = factor["points"]
        row[f"{factor['factor']}_reason"] = factor["reason"]
    sources = dict.fromkeys(e["source_url"] for e in result.evidence if e["source_url"])
    return {
        **row,
        **_contact(result),
        "evidence_links": " | ".join(sources),
        "qualified": yes_no(result.qualified),
        "outbound_allowed": "no",
        "data_class": result.run.data_class,
        "campaign_version": result.run.campaign_version,
        "run_id": str(result.run_id),
    }


# The saved parts of the points as columns. A canteen on site costs what a lunch gap would earn.
PARTS = {
    "headcount": "size_points",
    "lunch_gap": "lunch_points",
    "documented canteen": "lunch_points",
    "attendance": "office_days_points",
    "current_signal": "signals_points",
    "local_contact": "contact_points",
    "address": "delivery_points",
}
ERASED_SINCE = "not shown: a contact was erased after this run, rank again"
ABOUT = {"site": "this office", "city": "whole city"}


def _reported(result, field: str) -> str:
    """Every value on file with the place it is about, such as "60 (this office)"."""
    said = (
        f"{e['value']} ({ABOUT.get(e['scope'], 'whole company')})"
        for e in result.evidence
        if e["field"] == field
    )
    return "; ".join(dict.fromkeys(said)) or "unknown"


def _text(saved: dict) -> str:
    return saved["text"].format(**{k: str(v).replace("_", " ") for k, v in saved["values"].items()})


def _named(rank, facts: list[dict], erased_since: bool) -> dict:
    """Whoever earned the contact points. Read live, so an erased person stays erased.

    The run saved only a title. Once somebody was erased, nobody can tell whether it was the
    title of that person, so no name is shown until the employers are ranked again.
    """
    buyer = next((f for f in facts if f["factor"] == "buyer"), None)
    role = buyer["values"].get("role") if buyer else None
    if role and erased_since:
        named = {"contact_name": ERASED_SINCE, "contact_role": "unknown"}
        return {**named, "contact_fits_persona": "unknown", "contact_source": ""}
    people = list(rank.result.site.company.contacts.all()) if role else []
    # The ranking shortens a long title, such as "Head of People & Culture".
    found = [c for c in people if c.role == role] or [
        c for c in people if bare_role(c.role) == role
    ]
    found = [c for c in found if buyer and c.source_url == buyer["source"]] or found
    return {
        "contact_name": " / ".join(c.name for c in found) or "unknown",
        "contact_role": " / ".join(dict.fromkeys(c.role for c in found)) or "unknown",
        "contact_fits_persona": yes_no(bool(found) and rank.persona_contact),
        "contact_source": " | ".join(dict.fromkeys(c.source_url for c in found)),
    }


def recipient(rank) -> dict | None:
    """Whoever the campaign's messages are for: name and role. Read live as in the table."""
    if not rank.persona_contact:
        return None
    erased = ErasedContact.objects.filter(erased_at__gt=rank.run.created_at).exists()
    found = _named(rank, rank.why.get("facts", []), erased)
    if found["contact_name"] in ("unknown", ERASED_SINCE):
        return None
    # With " / " between the names it is one of them, and nobody can tell which.
    return {"name": found["contact_name"], "role": found["contact_role"]}


def _points(rank) -> dict:
    """From the parts saved with the run, such as "headcount 14; address 10"."""
    points = dict.fromkeys(PARTS.values(), 0.0)
    for part in filter(None, rank.points_by_part.split("; ")):
        name, value = part.rsplit(" ", 1)
        points[PARTS[name]] += float(value)
    return {name: round(value, 2) for name, value in points.items()}


def _websites() -> dict[str, str]:
    """By the reference of the office. A place known before discovery has another name there."""
    places = Candidate.objects.exclude(website="").order_by("pk")
    return {
        name: website
        for own, known, website in places.values_list("candidate_id", "match_of", "website")
        for name in filter(None, (known, own))
    }


def _ranked_row(rank, erased_since: bool, website: str = "") -> dict:
    """One employer as the dashboard shows it. All but the contact was saved with the run."""
    result, run = rank.result, rank.run
    facts, gaps = rank.why.get("facts", []), rank.why.get("gaps", [])
    signals = [_text(f) for f in facts if f["factor"] == "signals"]
    sources = dict.fromkeys(e["source_url"] for e in result.evidence if e["source_url"])
    return {
        "rank": rank.rank,
        "company": result.company_name,
        "status": rank.group,
        "points": float(rank.points),
        "tied_with": rank.tied - 1,
        "website": website or "unknown",
        "industry": result.industry or "unknown",
        "address": result.address or "unknown",
        "city": result.city or "unknown",
        "staff": _reported(result, "site_staff"),
        "canteen": _reported(result, "canteen"),
        "buying_signals": "; ".join(signals) or "none found",
        **_named(rank, facts, erased_since),
        "why": "; ".join(_text(f) for f in facts),
        "gaps": "; ".join(_text(g) for g in gaps),
        "missing_facts": rank.missing,
        **_points(rank),
        "sources": " | ".join(sources),
        "qualified": yes_no(result.qualified),
        "outbound_allowed": "no",
        "persona": run.settings["persona"],
        "checked_for": rank.as_of.isoformat(),
        "data_class": run.data_class,
        "run_id": str(run.pk),
        "site_id": result.site_ref,
    }


def _unranked_row(result, columns, website: str = "") -> dict:
    """An office that was scored but has no place in the saved order, for example a new one."""
    known = {
        "company": result.company_name,
        "status": "not ranked",
        "website": website or "unknown",
        "industry": result.industry or "unknown",
        "address": result.address or "unknown",
        "city": result.city or "unknown",
        "staff": _reported(result, "site_staff"),
        "canteen": _reported(result, "canteen"),
        "contact_name": "unknown",
        "qualified": yes_no(result.qualified),
        "outbound_allowed": "no",
        "persona": result.run.settings["persona"],
        "data_class": result.run.data_class,
        "run_id": str(result.run_id),
        "site_id": result.site_ref,
    }
    return dict.fromkeys(columns, "") | known


def file_name(run: CampaignRun) -> str:
    place = slugify(f"{run.settings['city']} {run.settings['persona']}")
    return f"leads-{place}-{run.data_class}-{timezone.localtime(run.created_at):%Y-%m-%d}.csv"


def rows_to_csv(rows: list[dict]) -> str:
    """The byte order mark makes Excel read umlauts correctly."""
    out = io.StringIO(newline="")
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in rows)
    return "\ufeff" + out.getvalue()


def run_to_csv(run: CampaignRun, with_names: bool = True, with_order: bool = True) -> str:
    """A ranked run in its saved order, and then the offices without a place in it.

    A run that was only scored has the strict score instead. So has the file for somebody who
    may not see the order.
    """
    results = run.results.order_by("rank").select_related("run", "site__company")
    results = results.prefetch_related("site__company__contacts")
    ranks = ResearchRank.objects.filter(run=run).order_by("rank")
    ranks = ranks.select_related("run", "result__site__company")
    if with_order and ranks:
        erased_since = ErasedContact.objects.filter(erased_at__gt=run.created_at).exists()
        ranks = ranks.prefetch_related("result__site__company__contacts")
        site = _websites()
        rows = [_ranked_row(x, erased_since, site.get(x.result.site_ref, "")) for x in ranks]
        rows += [
            _unranked_row(r, rows[0], site.get(r.site_ref, ""))
            for r in results.filter(research_rank__isnull=True)
        ]
    else:
        rows = [_row(r) for r in results]
    for row in rows if not with_names else ():
        if row["contact_name"] not in ("unknown", ERASED_SINCE):
            row["contact_name"] = "withheld, use --output"
    if not rows:
        rows = [{"warning": run.coverage_warning or "This run has no results."}]
    return rows_to_csv(rows)
