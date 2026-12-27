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
from crm.signals import signal_age_limits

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
    deep: bool = False  # Whether more than the standard pages were asked for.


def _go_deeper(visit: Visit, fetcher, city: str, limit: int) -> None:
    """Follow the most promising further links, for example the city's own career page."""
    seen = {page.url for page in visit.pages.values()}
    queue, done = [], set()
    for number in range(1, limit + 1):
        for key, page in visit.pages.items():
            if key not in done and key not in ("imprint", "terms"):
                done.add(key)
                queue += extract.deep_links(page.text, page.url, city, _kind(key))
        queue = sorted((row for row in queue if row[2] not in seen), key=lambda row: -row[0])
        if not queue:
            return
        _, kind, url = queue.pop(0)
        seen.add(url)
        try:
            visit.pages[f"{kind}-{number}"] = page = fetcher.get(url)
            seen.add(page.url)
        except Skipped as reason:
            visit.skipped[f"{kind}-{number}"] = str(reason)


def _kind(key: str) -> str:
    return key.partition("-")[0]


def _visit(website: str, fetcher, city: str = "", extra_pages: int = 0) -> Visit:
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
    if extra_pages:
        visit.deep = True
        _go_deeper(visit, fetcher, city, extra_pages)
        if any(extract.forbids_automation(extract.page_text(p.text)) for p in visit.pages.values()):
            fetcher.forget([page.url for page in visit.pages.values()])
            return Visit("Terms forbid automated use, nothing was kept")
    return visit


def _save_findings(site: Site, visit: Visit, earlier: dict, limits: dict[str, int]) -> dict:
    """Store evidence. Return what this visit found and what a person should check."""
    state, review = dict.fromkeys(FIELDS, "unknown"), []
    found: dict[tuple, dict] = {}
    numbers, canteens, kinds = {"site": set(), "city": set()}, set(), set()
    named = bool(earlier.get("manager_saved"))
    buyer, notes = earlier.get("buyer_role", ""), set()
    not_current: dict[str, None] = {}

    def add(name, value, scope, page, excerpt, event_date=None):
        """Collect repeated findings under one record, keeping every distinct excerpt."""
        row = found.setdefault((name, value, scope, page.url), {"excerpts": [], "dates": set()})
        row["read_on"] = dt.date.fromtimestamp(page.retrieved_at)
        row["dates"].add(event_date)
        if excerpt not in row["excerpts"]:
            row["excerpts"].append(excerpt)

    for key, page in visit.pages.items():
        kind = _kind(key)
        text = extract.page_text(page.text)
        read_on = dt.date.fromtimestamp(page.retrieved_at)
        for line in text.splitlines():
            if contains_address(line, site.address):
                add("listed_address", site.address, "site", page, site.address)
                state["address"] = "found"
                break
        for claim in extract.staff_claims(text, site.city, read_on):
            add("site_staff", str(claim.value), claim.scope, page, claim.quote)
            if claim.scope in numbers:
                numbers[claim.scope].add(claim.value)
        for span in extract.staff_ranges(text, site.city, read_on):
            add("city_staff_band", str(span), span.scope, page, span.quote)
        answer, quotes = extract.canteen(text, site.city)
        for value in {"conflict": ("yes", "no"), "unknown": ()}.get(answer, (answer,)):
            canteens.add(value)
            add("canteen", value, "city", page, " ".join(quotes))
        if visit.deep and kind in ("career", "about", "location"):
            for note in extract.meal_notes(text, site.city):
                add("meal_note", note.value, note.scope, page, note.excerpt)
                notes.add(note.value)
            # Saved once. If a person later erases the contact, it does not come back.
            if not buyer and (contact := extract.staff_contact(text)):
                buyer = contact[1]
                _save_contact(site, *contact, page.url, read_on)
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
                _save_contact(site, name, role, page.url, read_on)
                state["decision_maker"] = "found"
        for signal in extract.judged_signals(text, site.city, kind, read_on, limits):
            if signal.reason:
                not_current[f"{signal.reason}: {signal.excerpt[:300]} ({page.url})"] = None
                continue
            add("signal", signal.type, signal.scope, page, signal.excerpt, signal.event_date)
            if signal.scope == "city":
                kinds.add(signal.type)

    _store(site, visit, found)
    # A site figure and a city-wide figure may differ. Two different site figures may not.
    # Only a site figure answers how many people work at the site.
    staff = {
        k: "conflict" if len(v) > 1 else "found" if v else "unknown" for k, v in numbers.items()
    }
    state["site_staff"] = staff["site"]
    if canteens:
        state["canteen"] = "conflict" if len(canteens) > 1 else "found"
    return {
        "fields": state,
        "city_staff": staff["city"],
        "signal_notes": list(not_current),
        "review": "; ".join(review),
        "signals": sorted(kinds),
        "manager_saved": named,
        "buyer_role": buyer,
        "lunch_notes": sorted(notes),
    }


def _save_contact(site: Site, name: str, role: str, url: str, read_on: dt.date) -> None:
    Contact.objects.get_or_create(
        company=site.company,
        name=name,
        role=role,
        defaults={"source_url": url, "checked_on": read_on},
    )


def _store(site: Site, visit: Visit, found: dict[tuple, dict]) -> None:
    """Make the unverified evidence match the pages just read. Verified rows are never touched."""
    urls = {page.url for page in visit.pages.values()}
    old_rows = site.evidence.filter(source_url__in=urls, confidence="reported")
    for old in old_rows.exclude(value=site.address):  # The imported address is not a finding.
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
def _record(item: Candidate, visit: Visit, limits: dict[str, int]) -> None:
    site = Site.objects.select_related("company").get(
        data_class=DataClass.RESEARCH, site_id=item.candidate_id
    )
    try:
        with transaction.atomic():
            found = _save_findings(site, visit, item.audit, limits)
    except ValidationError as error:
        visit = Visit(f"Findings could not be saved: {'; '.join(error.messages)[:200]}")
        found = {
            "fields": dict.fromkeys(FIELDS, "unknown"),
            "review": "Read this website by hand",
            "signals": [],
            "manager_saved": bool(item.audit.get("manager_saved")),
            "buyer_role": item.audit.get("buyer_role", ""),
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


def audit_sample(run: DiscoveryRun, fetcher, *, extra_pages: int = 0) -> None:
    """Read up to three websites at a time. The fetcher itself paces each domain."""
    items = sampled(run)
    workers = run.campaign.later_settings["source_limits"]["domains"]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        visits = list(pool.map(lambda i: _visit(i.website, fetcher, i.city, extra_pages), items))
    limits = signal_age_limits(run.campaign.as_settings())
    for item, visit in zip(items, visits, strict=True):
        _record(item, visit, limits)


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
        "city_staff_found": sum(i.audit.get("city_staff") == "found" for i in items),
        "city_staff_in_conflict": sum(i.audit.get("city_staff") == "conflict" for i in items),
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
    # A managing director first, otherwise the published HR or office contact.
    contacts = sorted(
        site.company.contacts.all(), key=lambda c: c.role == item.audit.get("buyer_role")
    )
    contact = contacts[0] if contacts else None
    result = scored.results.filter(site=site).first()
    state = item.audit.get("fields", {})
    conflicts = {name for name, status in state.items() if status == "conflict"}
    conflicts |= {"city_staff"} if item.audit.get("city_staff") == "conflict" else set()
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
        "staff_ranges": listed("city_staff_band") or "none found",
        "site_staff_state": state.get("site_staff", "unknown"),
        "city_staff_state": item.audit.get("city_staff", "unknown"),
        "site_staff_accepted": "unknown" if site.site_staff is None else site.site_staff,
        "canteen": listed("canteen") or "unknown",
        "lunch_notes": listed("meal_note") or "none found",
        "all_contacts": " | ".join(f"{c.name}, {c.role}" for c in site.company.contacts.all()),
        "decision_maker": contact.name if contact else "unknown",
        "role": contact.role if contact else "unknown",
        "lunch_authority": contact.lunch_authority if contact else "unknown",
        "signals": listed("signal") or "none found",
        "signal_notes": " | ".join(item.audit.get("signal_notes", [])) or "none",
        "needs_checking": item.audit.get("review", ""),
        "possible_same_company": " | ".join(item.audit.get("possible_same_company", [])),
        "conflicts": ", ".join(sorted(conflicts)),
        "fully_enriched": "yes" if state and set(state.values()) == {"found"} else "no",
        "eligibility": result.eligibility if result else "not scored",
        "score": result.score if result else "",
        "reasons": " | ".join(result.eligibility_reasons) if result else "",
        "evidence_links": " | ".join(dict.fromkeys(e.source_url for e in evidence)),
        "checked_on": max((str(e.checked_on) for e in evidence), default=""),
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
