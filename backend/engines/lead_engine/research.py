"""Bring sourced research facts into the CRM and keep the estimated order with a scoring run.

Everything imported here stays "reported". Only a person can verify a fact, accept a value on a
site or confirm that somebody buys lunch.
"""

import datetime as dt
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction

from crm.contacts import add_contact, person_key
from crm.coverage import coverage_warning
from crm.models import Campaign, CampaignRun, Contact, DataClass, ErasedContact, Evidence, Site
from discovery.models import ResearchRank
from engines.lead_engine.decision_makers import bare_role, is_person, redact
from engines.lead_engine.discovery import candidates_of, existing_site, site_for
from engines.lead_engine.enrichment import NAME_WITHHELD
from engines.lead_engine.scoring import score_site
from engines.lead_engine.signals import closing_day
from engines.lead_engine.verification import build_facts, run_campaign

from .names import hide_names, hide_page, names_somebody, with_last_names, without_street_names

SCOPES = {"site": "site", "city": "city", "company": "group", "group": "group"}
FIELDS = {"address": "listed_address", "contact": "public_contact"}
SAME_NAME = ("site_staff", "canteen", "attendance", "signal", "closed")
LUNCH_GAP = "lunch gap: "  # How a documented gap is kept among the meal notes.
REPORTED = Evidence.Confidence.REPORTED


@dataclass
class SavedResearch:
    run: CampaignRun
    new_evidence: int
    not_imported: Counter = field(default_factory=Counter)
    changed: list[str] = field(default_factory=list)  # Sites with another official result.


def _crm_field(fact: dict) -> tuple[str, str] | None:
    """The CRM's name and wording for a fact, or None if it has no place there."""
    name, value = fact["field"], fact["value"]
    if name == "site_staff" and fact["low"] != fact["high"]:
        return "city_staff_band", value  # The CRM keeps a range apart from an exact number.
    if name == "site_staff":
        return name, str(fact["low"])
    if name in ("canteen", "attendance", "closed") and value.casefold() in ("yes", "no"):
        return name, value.casefold()  # As the CRM writes it, or a repeated import finds no match.
    if name == "canteen" and value.casefold() not in ("yes", "no"):
        return "meal_note", value
    if name == "lunch_gap":
        return "meal_note", f"{LUNCH_GAP}{value}"
    if name in SAME_NAME:
        return name, value
    return (FIELDS[name], value) if name in FIELDS else None


def without_names(facts: list[dict], company: str) -> list[dict]:
    """The facts as they may be copied into a run, which nobody can erase later.

    A person's name belongs to the contact alone. The contact also keeps the full address.
    """
    people, cleaned = with_last_names(f.get("person", "") for f in facts), []
    for fact in facts:
        text = fact["value"]
        if fact["field"] == "address":
            text = without_street_names(text, people)
        if "@" in text or names_somebody(text, people, company):
            raise ValidationError(
                f"the value of '{fact['field']}' names a person. Move it to the person column."
            )
        page = fact["source_url"]
        excerpt, url = hide_names(fact["excerpt"], people), hide_page(page, people, company)
        cleaned.append({**fact, "excerpt": excerpt, "source_url": url, "page": page})
    return cleaned


def _collect(facts: list[dict], left_out: Counter) -> dict[tuple, list[dict]]:
    """Facts by the key that makes evidence unique, so one page is one record."""
    found: dict[tuple, list[dict]] = {}
    for fact in facts:
        if target := _crm_field(fact):
            # Whoever buys lunch for the company buys it here too, unlike a contact of the group.
            own = target[0] == Evidence.Field.CONTACT and fact["scope"] == "company"
            scope = Evidence.Scope.COMPANY if own else SCOPES[fact["scope"]]
            key = (*target, scope, fact["source_url"])
            found.setdefault(key, []).append(fact)
        else:
            left_out[fact["field"]] += 1
    return found


def _details(name: str, rows: list[dict]) -> dict:
    quotes = dict.fromkeys(redact(row["excerpt"]) for row in rows)
    days = {row["event_date"] for row in rows}
    # Several dates do not fit one field. All of them stay readable in the text.
    exact = len(days) == 1
    stated = {row["published"] for row in rows if row["published"]}
    stated -= {str(day) for day in days} if exact else set()
    stated |= {f"reported on {row['reported_on']}" for row in rows if row["reported_on"]}
    return {
        "excerpt": NAME_WITHHELD if name == Evidence.Field.CONTACT else " / ".join(quotes)[:600],
        "event_date": next(iter(days)) if exact else None,
        "date_as_published": "; ".join(sorted(stated)),
        "checked_on": max(row["checked_on"] for row in rows),
    }


def import_facts(site: Site, facts: list[dict], left_out: Counter) -> int:
    """Store the facts as unverified evidence. Return how many records are new."""
    new = 0
    facts = without_names(facts, site.company.name)
    for (name, value, scope, url), rows in _collect(facts, left_out).items():
        details = _details(name, rows)
        record, created = Evidence.objects.get_or_create(
            site=site,
            field=name,
            value=value,
            scope=scope,
            source_url=url,
            defaults={**details, "confidence": REPORTED},
        )
        new += created
        if name == Evidence.Field.CONTACT:
            # Once only, so that a corrected or erased contact stays as a person left it.
            known = set(site.company.contacts.values_list("pk", flat=True))
            people = {" ".join(row.get("person", "").split()): row["page"] for row in rows}
            for person, page in people.items():
                if not is_person(person):
                    continue
                there = [person_key(c.name) for c in site.company.contacts.all()]
                # Somebody new in the same role is added. Whoever was erased or corrected is not.
                if created or person_key(person) not in there:
                    add_contact(site.company, person, value, page, details["checked_on"])
                there = {person_key(c.name): c for c in site.company.contacts.filter(role=value)}
                if contact := there.get(person_key(person)):
                    if contact.pk in known and not contact.named_in.exists():
                        contact.named_in.add(*_certain(contact))
                    contact.named_in.add(record)  # Which office this person was named for.
                there = [person_key(c.name) for c in site.company.contacts.all()]
                left_out["contact"] += person_key(person) not in there
        if created or record.confidence != REPORTED:
            continue
        if record.checked_on > details["checked_on"]:
            details = {}  # The newer reading stays, but the fact is now a person's as well.
        details["origin"] = Evidence.Origin.IMPORTED
        if any(getattr(record, key) != value for key, value in details.items()):
            for key, value in details.items():
                setattr(record, key, value)
            record.save()
    return new


def _official(site: Site, campaign: Campaign) -> tuple[float, str]:
    settings = campaign.as_settings()
    score = score_site(build_facts(site, settings), settings)
    return float(score.score), score.eligibility


def _estimate(row: dict) -> tuple:
    """What the order rests on. Rows that agree in all of it are separated by identifier only."""
    return row["group"], row["research_points"], len(row["missing"].split("; "))


@transaction.atomic
def save_research(
    campaign: Campaign,
    facts: dict[str, list[dict]],
    rows: list[dict],
    today: dt.date,
    run_id: UUID | None = None,
) -> SavedResearch:
    """Import the facts, score as usual, and keep the research order beside the official result."""
    refuse_changed(campaign)  # `rows` follow the old settings, the run would keep the new.
    if warning := coverage_warning(campaign):
        raise ValidationError(warning)
    items = {c.candidate_id: c for c in candidates_of(campaign)}
    left_out, new, sites, before = Counter(), 0, {}, {}
    for row in rows:
        name = row["site_id"]
        site = existing_site(items[name])
        if not site and (row["group"] == "rejected" or name not in facts):
            continue  # Nothing was researched, or it is not a target. The export still lists it.
        if site:
            before.setdefault(site.pk, _official(site, campaign))
        site = site or site_for(items[name])
        try:
            new += import_facts(site, facts.get(name, []), left_out)
        except ValidationError as error:
            raise ValidationError(f"{name}: {'; '.join(error.messages)}") from error
        if site.pk not in sites.values():  # Two places can be one record. The better one counts.
            sites[name] = site.pk
    run = run_campaign(campaign, DataClass.RESEARCH, also=sites.values(), run_id=run_id)
    results = {result.site_id: result for result in run.results.all()}
    rows = [row for row in rows if row["site_id"] in sites]  # The others take no place in the run.
    changed = [
        result.site_ref
        for pk, result in results.items()
        if pk in before and before[pk] != (float(result.score), result.eligibility)
    ]
    ties = Counter(_estimate(row) for row in rows)
    ResearchRank.objects.bulk_create(
        ResearchRank(
            run=run,
            result=results[sites[row["site_id"]]],
            rank=place,
            group=row["group"],
            points=Decimal(str(row["research_points"])),
            points_by_part=row["points_by_part"],
            tied=ties[_estimate(row)],
            contact_kind=row["kind"],
            persona_contact=row["persona_contact"] == "yes",
            fit=row["fit"],
            evidence_quality=row["evidence_quality"],
            reasons=row["reasons"],
            missing=row["missing"],
            why=row["why"],
            as_of=today,
        )
        for place, row in enumerate(rows, 1)
    )
    return SavedResearch(run, new, +left_out, sorted(changed))


def refuse_changed(campaign: Campaign) -> None:
    """Stop if somebody saved the campaign after `campaign` was read."""
    now = Campaign.objects.get(pk=campaign.pk)
    old, new = (
        json.dumps([c.as_settings(), c.source_region], sort_keys=True) for c in (campaign, now)
    )
    if old != new:
        raise ValidationError(
            "The campaign was changed while this was running, so no run was saved. Start again."
        )


def facts_on_file(campaign: Campaign) -> list[dict]:
    """What the CRM knows about this campaign's places, as rows for the research order.

    The address from the map is left out, because it is the claim that a source should confirm.
    """
    rows = []
    for item in candidates_of(campaign):
        if not (site := existing_site(item)):
            continue
        on_map = item.source_url if item.candidate_id.startswith("osm-") else ""
        for e in site.evidence.exclude(field=Evidence.Field.CONTACT):
            if e.source_url != on_map and (named := _ranking_field(e)):
                rows.append(_row(item.candidate_id, named, e.scope, e, e.excerpt))
        for c in site.company.contacts.all():
            scope = _contact_scope(c, site)
            role = bare_role(c.role) or c.role  # It ends in a ranking that nobody can delete.
            row = _row(item.candidate_id, ("contact", role), scope, c, NAME_WITHHELD)
            rows.append({**row, "person": c.name})
    return [row for row in rows if row["scope"] in SCOPES]


def _on_file(contact: Contact):
    return Evidence.objects.filter(
        site__company=contact.company, field=Evidence.Field.CONTACT, value=contact.role
    )


def _certain(contact: Contact) -> list[Evidence]:
    """The evidence that can mean nobody else, for a contact on file without a link."""
    only = contact.company.contacts.filter(role=contact.role).count() == 1
    return list(_on_file(contact)) if only and not ErasedContact.objects.exists() else []


def _contact_scope(contact: Contact, site: Site) -> str:
    """Whom a contact of the company speaks for at this office. In doubt, the narrower claim."""
    if linked := list(contact.named_in.all()):
        here = {e.scope for e in linked if e.site == site}  # All of it names this very person.
        widest = (scope for scope in ("site", "company", "group") if scope in here)
        return next(widest, None) or _narrowest(linked, site)
    # Without a link, the role and the page have to tell.
    if known := {e.scope for e in _certain(contact) if e.site == site}:
        # Nobody else can be meant, whichever page names this person for this office.
        return next((scope for scope in ("site", "company") if scope in known), "group")
    # A page whose address names the person is on file with its start page only.
    url = urlsplit(contact.source_url)
    on_file = _on_file(contact)
    rows = list(on_file.filter(source_url=contact.source_url)) or list(
        on_file.filter(source_url=f"{url.scheme}://{url.netloc}/")
    )
    one_office = any(e.scope == Evidence.Scope.SITE for e in rows)
    if one_office and ErasedContact.objects.exists() and contact.company.sites.count() > 1:
        return "group"  # That office may have been the one of an erased person.
    return _narrowest(rows, site)


def _narrowest(rows: list[Evidence], site: Site) -> str:
    here = {e.scope for e in rows if e.site == site}
    # Known only for another office, a contact is no more than a way into the company.
    elsewhere = {"group" if e.scope == "site" else e.scope for e in rows}
    said = here or elsewhere or {"company"}
    return next((scope for scope in ("group", "company", "site") if scope in said), "group")


def _ranking_field(e: Evidence) -> tuple[str, str] | None:
    """The opposite of `_crm_field`. None for evidence that the order does not use."""
    if e.field == Evidence.Field.CITY_STAFF_BAND and re.fullmatch(r"\d+-\d+", e.value):
        return "site_staff", e.value
    if e.field == Evidence.Field.MEAL_NOTE and e.value.startswith(LUNCH_GAP):
        return "lunch_gap", e.value.removeprefix(LUNCH_GAP)
    if e.field in SAME_NAME:
        return e.field, e.value
    return next(((name, e.value) for name, field in FIELDS.items() if field == e.field), None)


def _row(
    site_id: str, named: tuple[str, str], scope: str, source: Evidence | Contact, excerpt: str
) -> dict:
    row = dict.fromkeys(("event_date", "reported_on", "person"), "")
    row |= {"site_id": site_id, "field": named[0], "value": named[1], "scope": scope}
    row |= {"source_url": source.source_url, "excerpt": excerpt or named[1]}
    row |= {"checked_on": str(source.checked_on), "method": "manual"}
    if isinstance(source, Evidence):
        row["method"] = "automatic" if source.origin == Evidence.Origin.READ else "manual"
        inexact = source.date_as_published
        reported = re.search(r"reported on (\d{4}-\d\d-\d\d)", inexact)
        row["reported_on"] = reported[1] if reported else ""
        month = re.fullmatch(r"\d{4}-\d\d", inexact)
        row["event_date"] = str(source.event_date or (month[0] if month else ""))
        if source.field == Evidence.Field.CLOSED and not source.event_date:
            day = closing_day(inexact)
            row |= {"value": source.value if day is not None else "unclear"}
            row["event_date"] = day or ""
    return row
