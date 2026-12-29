"""Ranked CSV export that is safe to open in a spreadsheet."""

import csv
import io
import re

from crm.models import CampaignRun, Contact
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


def rows_to_csv(rows: list[dict]) -> str:
    """The byte order mark makes Excel read umlauts correctly."""
    out = io.StringIO(newline="")
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in rows)
    return "\ufeff" + out.getvalue()


def run_to_csv(run: CampaignRun, with_names: bool = True) -> str:
    results = run.results.order_by("rank").select_related("run", "site__company")
    rows = [_row(r) for r in results.prefetch_related("site__company__contacts")]
    for row in rows if not with_names else ():
        if row["contact_name"] != "unknown":
            row["contact_name"] = "withheld, use --output"
    if not rows:
        rows = [{"warning": run.coverage_warning or "This run has no results."}]
    return rows_to_csv(rows)
