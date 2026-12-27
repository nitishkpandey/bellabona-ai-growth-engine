"""Read the sampled employers' own websites and store what they say as unverified evidence."""

import csv
import datetime as dt
import io
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction

from crm.exports import safe_cell
from crm.models import CampaignRun, Company, Contact, DataClass, Evidence, Site
from crm.services import build_facts

from . import extract
from .matching import contains_address, mentions, similar_name
from .models import Candidate, DiscoveryRun
from .web import Page, Skipped

# The legal pages come first, because they may forbid reading the rest.
ORDER = ("imprint", "terms", "location", "about", "career", "news")
FIELDS = ("address", "industry", "site_staff", "canteen", "decision_maker")
NAME_WITHHELD = "Name is stored only as a contact, so it can be erased."


@dataclass
class Visit:
    outcome: str = "read"
    pages: dict[str, Page] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)


def _visit(website: str, fetcher) -> Visit:
    if not website:
        return Visit("none listed")
    visit = Visit()
    try:
        home = fetcher.get(website if "://" in website else f"https://{website}/")
    except Skipped as reason:
        return Visit(str(reason))
    visit.pages["home"] = home
    found = extract.links(home.text, home.url)
    for kind in ("home", *ORDER):
        if kind in found:
            try:
                visit.pages[kind] = fetcher.get(found[kind])
            except Skipped as reason:
                visit.skipped[kind] = str(reason)
        page = visit.pages.get(kind)
        if page and extract.forbids_automation(extract.page_text(page.text)):
            fetcher.forget([page.url for page in visit.pages.values()])
            return Visit("Terms forbid automated use, nothing was kept")
    return visit


def _save_findings(site: Site, visit: Visit, earlier: dict) -> dict:
    """Store evidence. Return what this visit found and what a person should check."""
    state, review = dict.fromkeys(FIELDS, "unknown"), []
    found: dict[tuple, dict] = {}
    numbers, canteens, kinds = {"site": set(), "city": set()}, set(), set()
    named = bool(earlier.get("manager_saved"))

    def add(name, value, scope, page, excerpt, event_date=None):
        """Collect repeated findings under one record, keeping every distinct excerpt."""
        row = found.setdefault((name, value, scope, page.url), {"excerpts": [], "dates": set()})
        row["read_on"] = dt.date.fromtimestamp(page.retrieved_at)
        row["dates"].add(event_date)
        if excerpt not in row["excerpts"]:
            row["excerpts"].append(excerpt)

    for kind, page in visit.pages.items():
        text = extract.page_text(page.text)
        read_on = dt.date.fromtimestamp(page.retrieved_at)
        for line in text.splitlines():
            if contains_address(line, site.address):
                add("listed_address", site.address, "site", page, site.address)
                state["address"] = "found"
                break
        for claim in extract.staff_claims(text, site.city):
            add("site_staff", str(claim.value), claim.scope, page, claim.quote)
            if claim.scope in numbers:
                numbers[claim.scope].add(claim.value)
        answer, quotes = extract.canteen(text, site.city)
        for value in {"conflict": ("yes", "no"), "unknown": ()}.get(answer, (answer,)):
            canteens.add(value)
            add("canteen", value, "city", page, " ".join(quotes))
        if kind == "imprint":
            person = extract.executive(text)
            if not contains_address(text, site.address) and not mentions(text, site.company.name):
                review.append("The legal notice names another company or address")
            elif named and not site.company.contacts.filter(source_url=page.url).exists():
                review.append("A person removed the manager, so the name was not saved again")
            elif person:
                name, role = person
                named = True
                add("public_executive", role, "group", page, NAME_WITHHELD)
                Contact.objects.get_or_create(
                    company=site.company,
                    name=name,
                    role=role,
                    defaults={"source_url": page.url, "checked_on": read_on},
                )
                state["decision_maker"] = "found"
        for signal in extract.signals(text, site.city, kind, read_on):
            add("signal", signal.type, signal.scope, page, signal.excerpt, signal.event_date)
            if signal.scope == "city":
                kinds.add(signal.type)

    _store(site, visit, found)
    # A site figure and a city-wide figure may differ. Two different site figures may not.
    if any(numbers.values()):
        conflict = any(len(values) > 1 for values in numbers.values())
        state["site_staff"] = "conflict" if conflict else "found"
    if canteens:
        state["canteen"] = "conflict" if len(canteens) > 1 else "found"
    return {
        "fields": state,
        "review": "; ".join(review),
        "signals": sorted(kinds),
        "manager_saved": named,
    }


def _store(site: Site, visit: Visit, found: dict[tuple, dict]) -> None:
    """Make the unverified evidence match the pages just read. Verified rows are never touched."""
    urls = {page.url for page in visit.pages.values()}
    for old in site.evidence.filter(source_url__in=urls, confidence="reported"):
        if (old.field, old.value, old.scope, old.source_url) not in found:
            old.delete()
    settled = set(
        site.evidence.filter(source_url__in=urls, confidence="verified").values_list(
            "field", "scope", "source_url"
        )
    )
    for (name, value, scope, url), row in found.items():
        if name != "signal" and (name, scope, url) in settled:
            continue  # A person has already decided what this page says.
        dates = row["dates"]
        current, created = Evidence.objects.get_or_create(
            site=site,
            field=name,
            value=value,
            scope=scope,
            source_url=url,
            defaults={"confidence": "reported", "checked_on": row["read_on"]},
        )
        if created or current.confidence == "reported":
            current.excerpt = extract.redact(" / ".join(row["excerpts"]))[:600]
            current.checked_on = row["read_on"]
            # Several different dates cannot share one field. The excerpt still shows them.
            current.event_date = next(iter(dates)) if len(dates) == 1 else None
            current.save()


@transaction.atomic
def _record(item: Candidate, visit: Visit) -> None:
    site = Site.objects.select_related("company").get(
        data_class=DataClass.RESEARCH, site_id=item.candidate_id
    )
    try:
        with transaction.atomic():
            found = _save_findings(site, visit, item.audit)
    except ValidationError as error:
        visit = Visit(f"Findings could not be saved: {'; '.join(error.messages)[:200]}")
        found = {
            "fields": dict.fromkeys(FIELDS, "unknown"),
            "review": "Read this website by hand",
            "signals": [],
            "manager_saved": bool(item.audit.get("manager_saved")),
        }
    if site.company.industry:
        found["fields"]["industry"] = "found"
    others = Company.objects.filter(data_class=DataClass.RESEARCH).exclude(pk=site.company_id)
    item.audit = {
        "website": visit.outcome,
        "pages": {kind: page.url for kind, page in visit.pages.items()},
        "skipped": visit.skipped,
        **found,
        "possible_same_company": [c.name for c in others if similar_name(c.name, item.name)],
    }
    item.save(update_fields=["audit"])


def sampled(run: DiscoveryRun) -> list[Candidate]:
    return list(run.candidates.filter(candidate_id__in=run.sample.get("ids", [])))


def audit_sample(run: DiscoveryRun, fetcher) -> None:
    """Read up to three websites at a time. The fetcher itself paces each domain."""
    items = sampled(run)
    workers = run.campaign.later_settings["source_limits"]["domains"]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        visits = list(pool.map(lambda item: _visit(item.website, fetcher), items))
    for item, visit in zip(items, visits, strict=True):
        _record(item, visit)


# --- results -------------------------------------------------------------------------------


def _signals(run: DiscoveryRun):
    ids = [item.candidate_id for item in sampled(run)]
    return Evidence.objects.filter(
        site__data_class=DataClass.RESEARCH, site__site_id__in=ids, field="signal"
    )


def summary(run: DiscoveryRun) -> dict:
    """Counts only, without names of people."""
    items = sampled(run)
    states = [item.audit.get("fields", {}) for item in items]
    signals = _signals(run)
    return {
        "discovery": run.counts,
        "sample": len(items),
        "seed": run.sample["seed"],
        "population": run.sample["population"],
        "website_outcomes": dict(Counter(item.audit.get("website") for item in items)),
        "fields_found": {f: sum(s.get(f) == "found" for s in states) for f in FIELDS},
        "fields_in_conflict": {f: sum(s.get(f) == "conflict" for s in states) for f in FIELDS},
        "signals_found": {
            kind: sum(kind in item.audit.get("signals", []) for item in items)
            for kind in run.campaign.signal_types
        },
        "signals_without_city": signals.filter(scope="unspecified").count(),
        "verified_by_a_person": Evidence.objects.filter(
            site__site_id__in=[i.candidate_id for i in items], confidence="verified"
        ).count(),
    }


def _row(item: Candidate, scored: CampaignRun) -> dict:
    site = Site.objects.select_related("company").get(
        data_class=DataClass.RESEARCH, site_id=item.candidate_id
    )
    evidence = list(site.evidence.all())
    contact = site.company.contacts.first()
    result = scored.results.filter(site=site).first()
    state = item.audit.get("fields", {})
    conflicts = {name for name, status in state.items() if status == "conflict"}
    conflicts |= set(build_facts(site, scored.settings).conflicts)

    def listed(name):
        return " | ".join(
            f"{e.value} ({e.scope}): {e.excerpt}" for e in evidence if e.field == name
        )

    return {
        "candidate_id": item.candidate_id,
        "company": site.company.name,
        "industry": site.company.industry or "unknown",
        "address": site.address,
        "city": site.city,
        "distance_km": item.distance_km,
        "website": item.website or "unknown",
        "website_result": item.audit.get("website", "not read"),
        "address_on_website": state.get("address", "unknown"),
        "staff_found": listed("site_staff") or "unknown",
        "site_staff_accepted": "unknown" if site.site_staff is None else site.site_staff,
        "canteen": listed("canteen") or "unknown",
        "decision_maker": contact.name if contact else "unknown",
        "role": contact.role if contact else "unknown",
        "lunch_authority": contact.lunch_authority if contact else "unknown",
        "signals": listed("signal") or "none found",
        "needs_checking": item.audit.get("review", ""),
        "possible_same_company": " | ".join(item.audit.get("possible_same_company", [])),
        "conflicts": ", ".join(sorted(conflicts)),
        "fully_enriched": "yes" if state and set(state.values()) == {"found"} else "no",
        "eligibility": result.eligibility if result else "not scored",
        "score": result.score if result else "",
        "reasons": " | ".join(result.eligibility_reasons) if result else "",
        "evidence_links": " | ".join(dict.fromkeys(e.source_url for e in evidence)),
        "checked_on": max(str(e.checked_on) for e in evidence),
    }


def review_csv(run: DiscoveryRun, scored: CampaignRun) -> str:
    rows = [_row(item, scored) for item in sampled(run)]
    out = io.StringIO("\ufeff", newline="")
    out.seek(0, io.SEEK_END)
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in rows)
    return out.getvalue()
