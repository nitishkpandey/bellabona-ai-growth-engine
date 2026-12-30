"""Read the sampled employers' own websites and store what they say as unverified evidence."""

import csv
import datetime as dt
import io
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from crm.contacts import add_contact
from crm.models import CampaignRun, Company, DataClass, Evidence, Site
from discovery.models import Candidate, DiscoveryRun
from engines.lead_engine import extract, shortlist
from engines.lead_engine.names import hide_names, hide_page, with_last_names
from engines.lead_engine.shortlist import contact_kind
from engines.lead_engine.signals import signal_age_limits
from integrations.scraping.web import Forbidden, Page, Skipped, base_domain

from . import canteen, decision_makers, headcount, signals
from .deduplication import contains_address, mentions, similar_name
from .export import safe_cell
from .verification import build_facts

# The legal pages come first, because they may forbid reading the rest.
ORDER = ("imprint", "terms", "location", "about", "career", "news")
CRITERIA = json.loads(shortlist.CRITERIA.read_text("utf-8"))
FIELDS = ("address", "industry", "site_staff", "canteen", "decision_maker")
REMOVED = "A person removed the manager, so the name was not saved again"
DIFFERS = "The legal notice names another manager than the saved contact. Check which is right"
NAME_WITHHELD = "Name is stored only as a contact, so it can be erased."


@dataclass
class Visit:
    outcome: str = "read"
    pages: dict[str, Page] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)
    banned: list[str] = field(default_factory=list)  # Pages of a site that forbids this reading.
    refused: list[str] = field(default_factory=list)  # Single pages that forbid it.
    deep: bool = False  # Whether more than the standard pages were asked for.


def _go_deeper(visit: Visit, fetcher, city: str, limit: int) -> None:
    """Follow the most promising further links, for example the city's own career page."""
    seen = {page.url for page in visit.pages.values()}
    queue: list[tuple[int, str, str]] = []
    done: set[str] = set()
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
            _skip(visit, f"{kind}-{number}", url, reason)


def _skip(visit: Visit, key: str, url: str, reason: Skipped) -> None:
    visit.skipped[key] = str(reason)
    if isinstance(reason, Forbidden):  # Only this page: the rest of the website may be read.
        visit.refused += {url, reason.url} - {""}


def _kind(key: str) -> str:
    return key.partition("-")[0]


def _visit(website: str, fetcher, city: str = "", extra_pages: int = 0) -> Visit:
    if not website:
        return Visit("none listed")
    visit = Visit()
    website = website if "://" in website else f"https://{website}/"
    try:
        home = fetcher.get(website)
    except Forbidden as reason:  # Earlier findings go too, as if the terms forbade it.
        banned = [website, *({reason.url} - {"", website})]
        fetcher.forget(banned)
        return Visit(str(reason), banned=banned)
    except Skipped as reason:
        return Visit(str(reason))
    visit.pages["home"] = home
    found = extract.links(home.text, home.url)
    for kind in ("home", *ORDER):
        if kind in found:
            try:
                visit.pages[kind] = fetcher.get(found[kind])
            except Skipped as reason:
                _skip(visit, kind, found[kind], reason)
        page = visit.pages.get(kind)
        if page and extract.forbids_automation(extract.page_text(page.text)):
            return _forbidden(visit, fetcher)
    if extra_pages:
        visit.deep = True
        _go_deeper(visit, fetcher, city, extra_pages)
        if any(extract.forbids_automation(extract.page_text(p.text)) for p in visit.pages.values()):
            return _forbidden(visit, fetcher)
    return visit


def _forbidden(visit: Visit, fetcher) -> Visit:
    pages = [page.url for page in visit.pages.values()]
    fetcher.forget(pages)
    return Visit("Terms forbid automated use, nothing was kept", banned=pages)


def _remove_findings(site: Site, pages: list[str], whole_website: bool = True) -> str:
    """Delete what the reader once found there. Return what a person must decide."""
    domains = {base_domain(url) for url in pages}

    def there(row) -> bool:
        if not whole_website:
            return row.source_url in pages
        try:
            return base_domain(row.source_url) in domains
        except ValueError:
            return False

    rows = [e for e in site.evidence.all() if there(e)]
    kept = [e for e in rows if e.origin != Evidence.Origin.READ or e.confidence != "reported"]
    site.evidence.filter(pk__in={e.pk for e in rows} - {e.pk for e in kept}).delete()
    left = len(kept) + sum(there(contact) for contact in site.company.contacts.all())
    if not left:
        return ""
    source = "website" if whole_website else "page"
    return f"The {source} forbids automated use. Check {left} records that name it as their source"


def _named_people(site: Site, visit: Visit) -> list[str]:
    """Whoever this company's contacts or the pages just read name."""
    names = set(site.company.contacts.values_list("name", flat=True))
    for page in visit.pages.values():
        text = extract.page_text(page.text)
        manager = decision_makers.executive(text)
        names |= {found[0] for found in [*decision_makers.staff_contacts(text), manager] if found}
    return with_last_names(names)


def _roles_on_file(site: Site) -> list[str]:
    """Roles of local contacts. A manager from the legal notice is no source for contacts."""
    legal = site.evidence.filter(field="public_executive").values_list("source_url", flat=True)
    return list(site.company.contacts.exclude(source_url__in=legal).values_list("role", flat=True))


def _wanted_contacts(
    text: str, persona: str, saved: set[str], company: str
) -> list[tuple[str, str]]:
    """The first office or HR contact, and one for the campaign's persona. Nobody else is kept.

    One of each kind is enough. Someone a person erased is refused when the contact is saved.
    """
    wanted = contact_kind(persona, CRITERIA)
    found = [
        (name, decision_makers.bare_role(role))
        for name, role in decision_makers.staff_contacts(text, company)
    ]
    match = next((c for c in found if contact_kind(c[1], CRITERIA) == wanted), None)
    chosen = [match] if match and wanted not in saved else []
    if not saved and not chosen and (first := decision_makers.staff_contact(text, company)):
        chosen.append(
            (first[0], decision_makers.bare_role(first[1]))
        )  # Not the number behind the role.
    return chosen


def _save_findings(
    site: Site,
    visit: Visit,
    earlier: dict,
    limits: dict[str, int],
    people: list[str],
    persona: str,
) -> dict:
    """Store evidence. Return what this visit found and what a person should check."""
    state, review = dict.fromkeys(FIELDS, "unknown"), []
    found: dict[tuple, dict] = {}
    numbers, canteens, kinds = {"site": set(), "city": set()}, set(), set()
    named = bool(earlier.get("manager_saved"))
    buyer, notes = decision_makers.bare_role(earlier.get("buyer_role", "")), set()
    saved_kinds = {contact_kind(role, CRITERIA) for role in [buyer, *_roles_on_file(site)] if role}
    company = site.company.name
    not_current: dict[str, None] = {}

    def add(name, value, scope, page, excerpt, event_date=None):
        """Collect repeated findings under one record, keeping every distinct excerpt."""
        url = hide_page(page.url, people, company)
        excerpt = hide_names(excerpt, people)
        row = found.setdefault((name, value, scope, url), {"excerpts": [], "dates": set()})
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
        for claim in headcount.staff_claims(text, site.city, read_on):
            add("site_staff", str(claim.value), claim.scope, page, claim.quote)
            if claim.scope in numbers:
                numbers[claim.scope].add(claim.value)
        for span in headcount.staff_ranges(text, site.city, read_on):
            add("city_staff_band", str(span), span.scope, page, span.quote)
        answer, quotes = canteen.canteen(text, site.city)
        for value in {"conflict": ("yes", "no"), "unknown": ()}.get(answer, (answer,)):
            canteens.add(value)
            add("canteen", value, "city", page, " ".join(quotes))
        if visit.deep and kind in ("career", "about", "location"):
            for note in canteen.meal_notes(text, site.city):
                add("meal_note", note.value, note.scope, page, note.excerpt)
                notes.add(note.value)
            for name, role in _wanted_contacts(text, persona, saved_kinds, company):
                buyer = role
                saved_kinds.add(contact_kind(role, CRITERIA))
                add_contact(site.company, name, role, page.url, read_on)
        if kind == "imprint":
            person = decision_makers.executive(text)
            if not contains_address(text, site.address) and not mentions(text, site.company.name):
                review.append("The legal notice names another company or address")
            elif named and not site.company.contacts.filter(source_url=page.url).exists():
                review.append(REMOVED)
            elif person:
                name, role = person
                add("public_executive", role, "group", page, NAME_WITHHELD)
                known, named = named, True
                if known:  # The name on file may be a correction, so another one is a question.
                    state["decision_maker"] = "found"
                    if not site.company.contacts.filter(name=name).exists():
                        review.append(DIFFERS)
                elif add_contact(site.company, name, role, page.url, read_on):
                    state["decision_maker"] = "found"
                else:
                    review.append(REMOVED)
        for signal in signals.judged_signals(text, site.city, kind, read_on, limits):
            if signal.reason:
                quote, url = (
                    hide_names(signal.excerpt, people),
                    hide_page(page.url, people, company),
                )
                not_current[f"{signal.reason}: {quote[:300]} ({url})"] = None
                continue
            add("signal", signal.type, signal.scope, page, signal.excerpt, signal.event_date)
            if signal.scope == "city":
                kinds.add(signal.type)

    pages = {page.url for page in visit.pages.values()}
    _store(site, pages | {hide_page(url, people, company) for url in pages}, found)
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


def _store(site: Site, urls: set[str], found: dict[tuple, dict]) -> None:
    """Make what the reader found match the pages just read.

    Verified rows, and rows that a person imported or entered, are never touched.
    """
    old_rows = site.evidence.filter(source_url__in=urls, confidence="reported", origin="read")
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
            defaults={"confidence": "reported", "checked_on": row["read_on"], "origin": "read"},
        )
        if created or (current.confidence == "reported" and current.origin == "read"):
            current.excerpt = decision_makers.redact(" / ".join(row["excerpts"]))[:600]
            current.checked_on = row["read_on"]
            # Several different dates cannot share one field. The excerpt still shows them.
            current.event_date = next(iter(dates)) if len(dates) == 1 else None
            current.save()


@transaction.atomic
def _record(item: Candidate, visit: Visit, limits: dict[str, int], persona: str) -> None:
    site = Site.objects.select_related("company").get(
        data_class=DataClass.RESEARCH, site_id=item.candidate_id
    )
    # Another campaign may have read this place before. A person it erased stays erased.
    audits = Candidate.objects.filter(candidate_id=item.candidate_id).values_list(
        "audit", flat=True
    )
    earlier = {
        "manager_saved": any(a.get("manager_saved") for a in audits),
        "buyer_role": next((a["buyer_role"] for a in audits if a.get("buyer_role")), ""),
    }
    people = _named_people(site, visit)
    try:
        with transaction.atomic():
            found = _save_findings(site, visit, earlier, limits, people, persona)
            if visit.banned:
                found["review"] = _remove_findings(site, visit.banned)
            elif left := _remove_findings(site, visit.refused, whole_website=False):
                found["review"] = "; ".join(filter(None, [found["review"], left]))
    except ValidationError as error:
        visit = Visit(f"Findings could not be saved: {'; '.join(error.messages)[:200]}")
        found = {
            "fields": dict.fromkeys(FIELDS, "unknown"),
            "review": "Read this website by hand",
            "signals": [],
            **earlier,
        }
    if site.company.industry:
        found["fields"]["industry"] = "found"
    others = Company.objects.filter(data_class=DataClass.RESEARCH).exclude(pk=site.company_id)
    item.audit = {
        "website": visit.outcome,
        "read": {**item.audit.get("read", {}), persona: timezone.now().isoformat()},
        "pages": {
            kind: hide_page(page.url, people, site.company.name)
            for kind, page in visit.pages.items()
        },
        "skipped": visit.skipped,
        **found,
        "possible_same_company": [c.name for c in others if similar_name(c.name, item.name)],
    }
    item.save(update_fields=["audit"])


def sampled(run: DiscoveryRun) -> list[Candidate]:
    return list(run.candidates.filter(candidate_id__in=run.sample.get("ids", [])))


def audit_sample(
    run: DiscoveryRun, fetcher, *, extra_pages: int = 0, only: list[str] | None = None
) -> None:
    """Read up to three websites at a time. The fetcher itself paces each domain.

    Each company is saved as soon as it is read, so an interrupted run keeps what it has.
    """
    items = [i for i in sampled(run) if only is None or i.candidate_id in only]
    workers = run.campaign.later_settings["source_limits"]["domains"]
    limits, persona = signal_age_limits(run.campaign.as_settings()), run.campaign.persona
    with ThreadPoolExecutor(max_workers=workers) as pool:
        visits = pool.map(lambda i: _visit(i.website, fetcher, i.city, extra_pages), items)
        try:
            for item, visit in zip(items, visits, strict=True):
                _record(item, visit, limits, persona)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise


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
