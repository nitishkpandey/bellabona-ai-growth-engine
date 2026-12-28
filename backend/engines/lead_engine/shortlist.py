"""Turn researched facts into a repeatable research shortlist.

Facts are input data with a source. This module holds no employer names and saves nothing to the
CRM. Points here only order the research: the official score still needs verified evidence.
"""

import calendar
import csv
import datetime as dt
import re
from collections import Counter
from pathlib import Path

from crm.contacts import plain_role
from crm.coverage import same_place
from crm.models import Campaign, CampaignRun, DataClass, Evidence, ScoreResult
from discovery.models import Candidate
from engines.lead_engine.decision_makers import is_person
from engines.lead_engine.discovery import candidates_of
from engines.lead_engine.signals import (
    MOVE,
    VACANCY,
    signal_age_limits,
    why_not_current,
    why_not_fresh,
)

from .sources import OWN_PAGES
from .targets import _place as address_form

CRITERIA = Path(__file__).parent / "research_ranking.json"
FIELDS = ("site_staff", "address", "contact", "buyer_authority", "canteen", "lunch_gap")
FIELDS += ("attendance", "signal", "distance_km", "single_workplace")
SCOPES = {"site", "company", "city", "group"}
COLUMNS = ("site_id", "field", "value", "scope", "source_url", "excerpt", "event_date")
COLUMNS += ("checked_on", "method")
LOCAL = ("site", "company")
LEGAL_NOTICE = r"impressum|imprint|legal-?notice"
OUT = {Candidate.Status.AGENCY, Candidate.Status.NON_TARGET, Candidate.Status.DUPLICATE}


class FactProblem(Exception):
    """The list of facts cannot be used as it is."""


def _days(text: str) -> tuple[dt.date | None, dt.date | None]:
    """The exact day, and the last possible one. A month alone never becomes an exact day."""
    if re.fullmatch(r"\d{4}-\d\d", text):
        year, month = int(text[:4]), int(text[5:])
        return None, dt.date(year, month, calendar.monthrange(year, month)[1])
    day = dt.date.fromisoformat(text) if text else None
    return day, day


def _staff_range(value: str) -> tuple[int, int]:
    """A single figure or a published range, such as 85 or 100-200."""
    match = re.fullmatch(r"(\d+)(?:-(\d+))?", value)
    if not match or int(match[2] or match[1]) < int(match[1]):
        raise ValueError("site_staff must look like 85 or 100-200")
    return int(match[1]), int(match[2] or match[1])


def read_facts(path: Path, known: set[str]) -> dict[str, list[dict]]:
    """Facts per site. Any unusable row stops the run, so that nothing is lost silently."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if missing := set(COLUMNS) - set(reader.fieldnames or ()):
                raise FactProblem(f"Missing columns: {', '.join(sorted(missing))}")
            rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as error:
        raise FactProblem(f"Cannot read {path.name}: {type(error).__name__}") from error
    return parse_facts(rows, known)


def read_findings(path: Path) -> list[dict]:
    """The findings file of `check_sources`."""
    needed = ("employer_id", "url", "source_type", "field", "value", "scope", "event_date")
    needed += ("reported_on", "quote", "checked_on")
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = [{k: v or "" for k, v in row.items() if k} for row in csv.DictReader(handle)]
    except (OSError, UnicodeError, csv.Error) as error:
        raise FactProblem(f"Cannot read {path.name}: {type(error).__name__}") from error
    for number, row in enumerate(rows, start=1):
        if missing := [name for name in needed if name not in row]:
            raise FactProblem(f"{path.name}: missing columns: {', '.join(missing)}")
        try:
            for name in ("event_date", "reported_on", "checked_on"):
                if row[name] or name == "checked_on":
                    dt.date.fromisoformat(row[name])
        except ValueError:
            raise FactProblem(f"{path.name}, row {number}: unreadable date") from None
    return rows


def parse_usable(rows: list[dict], known: set[str]) -> tuple[dict[str, list[dict]], list[str]]:
    """As parse_facts, but one unusable row costs only that row. Also returns what was wrong."""
    usable, problems = [], []
    for row in rows:
        try:
            parse_facts([row], known)
            usable.append(row)
        except FactProblem as problem:
            reason = str(problem).partition(": ")[2]
            problems.append(f"{row['site_id']}, {row['field']}: {reason}")
    return parse_facts(usable, known), problems


def parse_facts(rows: list[dict], known: set[str]) -> dict[str, list[dict]]:
    """Checked facts per site from the text of a table."""
    facts: dict[str, list[dict]] = {}
    for number, raw in enumerate(rows, start=1):
        row = {k: (v or "").strip() for k, v in raw.items() if k}
        try:
            row["published"] = row["event_date"]
            row["event_date"], row["latest"] = _days(row["event_date"])
            row["checked_on"] = _days(row["checked_on"])[0]
            row["reported_on"] = _days(row.get("reported_on", ""))[0]
            if row["field"] == "contact" and "@" not in row["value"]:  # That is refused later.
                row["value"] = plain_role(row["value"])
            if row["field"] == "site_staff":
                row["low"], row["high"] = _staff_range(row["value"])
            if row["field"] == "distance_km":
                row["km"] = float(row["value"])
        except ValueError as error:
            # The cell itself is not repeated: with shifted columns it could be a name.
            reason = str(error) if "must look like" in str(error) else "unreadable date or number"
            raise FactProblem(f"Row {number}: {reason}") from None
        problem = ""
        if row["site_id"] not in known:
            problem = "unknown site_id"
        elif row["field"] not in FIELDS:
            problem = f"field is not one of {', '.join(FIELDS)}"
        elif row["scope"] not in SCOPES:
            problem = f"scope is not one of {', '.join(sorted(SCOPES))}"
        elif not row["value"] or not row["excerpt"] or not row["checked_on"]:
            problem = "value, excerpt and checked_on are required"
        elif not re.match(r"https?://", row["source_url"]):
            problem = "source_url is not a web address"
        if problem:
            raise FactProblem(f"Row {number}: {problem}")
        rows_of_site = facts.setdefault(row["site_id"], [])
        if row not in rows_of_site:  # The same finding twice counts once.
            rows_of_site.append(row)
    return facts


def join_signals(
    facts: list[dict], findings: list[dict], known: set[str], limits: dict[str, int], today: dt.date
) -> tuple[list[dict], list[str]]:
    """Facts with the current signals of `check_sources` added, and why others were left out.

    Employers are joined by identifier only. An automatic signal replaces a manual one of the same
    type, and other manual rows keep their label. A staffing firm's adverts never count.
    """
    if strangers := {f["employer_id"] for f in findings} - known:
        raise FactProblem(f"Findings about an unknown employer: {', '.join(sorted(strangers))}")
    staffing = {
        f["employer_id"]
        for f in findings
        if (f["field"], f["value"]) == ("not_current", f"{VACANCY}: staffing firm")
    }
    added, left_out = [], []
    for f in findings:
        if f["field"] != "signal":
            continue
        kind, checked = f["value"], dt.date.fromisoformat(f["checked_on"])
        day = dt.date.fromisoformat(f["event_date"] or f["reported_on"] or "9999-12-31")
        reason = ""
        if not re.match(r"https?://", f["url"]) or not f["quote"]:
            reason = "source without address or quote"
        elif kind == VACANCY and f["source_type"] not in OWN_PAGES:
            reason = "source is not the employer"
        elif f["scope"] not in ("site", "city"):
            reason = "scope is not local"
        elif checked > today:
            reason = "checked in the future"
        elif kind == VACANCY and f["employer_id"] in staffing:
            reason = "staffing firm"
        else:
            reason = why_not_fresh(kind, None if day.year == 9999 else day, checked, today, limits)
        if reason:
            left_out.append(f"{f['employer_id']}: {kind}: {reason}")
            continue
        row = dict.fromkeys((*COLUMNS, "reported_on", "person"), "")
        row |= {k: f[k] for k in ("field", "value", "scope", "event_date", "reported_on")}
        row |= {"site_id": f["employer_id"], "source_url": f["url"], "excerpt": f["quote"]}
        row |= {"checked_on": f["checked_on"], "method": "automatic"}
        if row not in added:
            added.append(row)
    replaced = {(f["site_id"], f["value"]) for f in added}
    kept = []
    for f in facts:
        if f["field"] == "signal" and f["value"] == VACANCY and f["site_id"] in staffing:
            left_out.append(f"{f['site_id']}: {VACANCY}: staffing firm")
        elif f["field"] != "signal" or (f["site_id"], f["value"]) not in replaced:
            kept.append(f)
    return [*kept, *added], left_out


def contact_kind(role: str, criteria: dict) -> str:
    for kind, pattern in criteria["contact_roles"]:
        if re.search(pattern, role, re.I):
            return kind
    return "other"


def _headcount(facts: list[dict], low: int, high: int | None) -> dict:
    """Figures for the site, or a company total. The total needs proof of a single workplace."""
    rows = [f for f in facts if f["field"] == "site_staff"]
    single = _value(facts, "single_workplace") == "yes"
    local = [f for f in rows if f["scope"] == "site" or (single and f["scope"] == "company")]
    proven = bool(local)
    local = local or [f for f in rows if f["scope"] == "company"]
    found = {
        "staff": "unknown",
        "confidence": "",
        "staff_url": "",
        "staff_date": "",
        "staff_excerpt": "",
        "verdict": "missing",
        "wider_staff": "; ".join(f"{f['value']} ({f['scope']})" for f in rows if f not in local),
    }
    if not local:
        return found
    best = min(local, key=lambda f: (f["scope"] != "site", not f["published"], f["source_url"]))
    least, most = min(f["low"] for f in local), max(f["high"] for f in local)
    dated = "high" if best["published"] else "medium"
    confidence = dated if best["scope"] == "site" else "low"
    if most < low or (high is not None and least > high):
        verdict = "outside range"
        if not proven and least >= low:
            verdict = "unproven"  # A large total says nothing about a maximum for one site.
    elif not proven:
        verdict = "unproven"
    elif least < low or (high is not None and most > high):
        verdict = "conflict"
    elif least == low and confidence == "low":
        verdict = "conflict"  # Exactly the minimum needs a figure for this very site.
    else:
        verdict = "pass"
    return found | {
        "staff": str(least) if least == most else f"{least}-{most}",
        "confidence": confidence,
        "staff_url": best["source_url"],
        "staff_date": best["published"] or "undated",
        "staff_excerpt": best["excerpt"],
        "verdict": verdict,
    }


def _contact(facts: list[dict], criteria: dict) -> dict:
    """The best contact, with a name first. Without the name of a person nobody is a contact."""
    best = {"role": "", "kind": "none", "contact_scope": "", "contact_url": "", "share": 0.0}
    best["person"] = ""
    rows = [f for f in facts if f["field"] == "contact"]
    for f in sorted(rows, key=lambda f: (f["value"], f["source_url"], f.get("person", ""))):
        person = " ".join(f.get("person", "").split())
        person = person if is_person(person) else ""
        kind = contact_kind(f["value"], criteria)
        share = criteria["contact_share"].get(kind, 0.0)
        share *= criteria["contact_scope_share"].get(f["scope"], 0.0) * bool(person)
        if (share, bool(person)) > (best["share"], bool(best["person"])) or not best["role"]:
            best = {"role": f["value"], "kind": kind, "contact_scope": f["scope"]}
            best |= {"contact_url": f["source_url"], "share": share, "person": person}
    return best


def _fits_persona(facts: list[dict], persona: str, criteria: dict) -> bool:
    """Whether a named person here has the role this campaign writes to.

    A managing director counts as a possible decision-maker, without any proof of authority. One
    who is only named in the legal notice does not: that page is no source for contacts.
    """
    wanted = contact_kind(persona, criteria)
    for f in facts:
        if f["field"] != "contact" or f["scope"] not in LOCAL or not is_person(f.get("person", "")):
            continue
        kind = contact_kind(f["value"], criteria)
        if kind == "executive" and re.search(LEGAL_NOTICE, f["source_url"], re.I):
            continue
        if re.search(criteria.get("not_the_persona", {}).get(kind, "$^"), f["value"], re.I):
            continue  # A similar title, such as an assistant to the management.
        if kind == wanted if wanted != "other" else persona.casefold() in f["value"].casefold():
            return True
    return False


def _authority(facts: list[dict], person: str) -> str:
    """Only an undisputed yes about the selected contact is evidence of buying authority."""
    rows = [f for f in facts if f["field"] == "buyer_authority"]
    names = [" ".join(f.get("person", "").split()).casefold() for f in rows]
    wanted = person.casefold()
    about = [
        (f["value"].casefold(), name)
        for f, name in zip(rows, names, strict=True)
        if f["scope"] in LOCAL and name in ("", wanted)
    ]
    if person and ("yes", wanted) in about and {value for value, _ in about} == {"yes"}:
        return "evidence on file"
    return "not supported" if rows else "none"


def _signals(facts: list[dict], wanted: list[str], limits: dict[str, int], today: dt.date):
    """Current local signals by type, moves with only an announcement, and those out of date."""
    current, announced, other = {}, {}, []
    for f in facts:
        if f["field"] != "signal":
            continue
        reason = "" if f["value"] in wanted else "not tracked"
        reason = reason or ("" if f["scope"] in ("site", "city") else "not local")
        reason = reason or why_not_current(f["value"], f["excerpt"], today)
        dates = f["checked_on"], today, limits
        if not reason and f["latest"] and why_not_fresh(f["value"], f["latest"], *dates) == "old":
            reason = "old"  # Even the last day of a published month is too long ago.
        only_reported = f["value"] == MOVE and not f["published"] and f["reported_on"]
        day = f["reported_on"] if only_reported else f["event_date"]
        reason = reason or why_not_fresh(f["value"], day, *dates)
        if reason:
            other.append(f"{f['value']} ({reason})")
        elif only_reported:
            if f["value"] not in announced or f["method"] == "automatic":
                announced[f["value"]] = f
        elif f["value"] not in current or f["method"] == "automatic":
            current[f["value"]] = f
    announced = {kind: f for kind, f in announced.items() if kind not in current}
    return dict(sorted(current.items())), announced, sorted(other)


def _value(facts: list[dict], field: str) -> str:
    """The documented answer for this site, unknown, or conflict."""
    found = {f["value"] for f in facts if f["field"] == field and f["scope"] in LOCAL}
    return "conflict" if len(found) > 1 else next(iter(found), "unknown")


def _place(item: Candidate, facts: list[dict], campaign: Campaign) -> tuple[str, str]:
    """Kilometres, and whether the site is inside the radius: yes, no or unresolved."""
    known = [item.distance_km] if item.distance_km is not None else []
    known = known or [f["km"] for f in facts if f["field"] == "distance_km"]
    if known:
        km = max(known)
        return f"{km:g}", "yes" if km <= campaign.radius_km else "no"
    # Without coordinates, only an address in the campaign city itself is certainly in range.
    return "", "yes" if same_place(item.city, campaign.city) else "unresolved"


def _same_address(item: Candidate, sourced: str) -> bool:
    """Match street and house number, rejecting an explicitly different town."""

    def street(text: str) -> str:
        text = re.sub(r"[\s,|]*(?:\bDE?[- ]?)?\b\d{5}\b.*$", "", text.strip(), flags=re.I)
        return address_form(re.sub(rf"[\s,|]+{re.escape(item.city)}$", "", text, flags=re.I))

    town = re.search(r"\b\d{5}\b[\s,|]*(.+)$", sourced.strip())
    if town and not same_place(town[1], item.city):
        return False
    source_street = street(sourced)
    return bool(source_street) and source_street == street(item.address)


def assess(item: Candidate, facts: list[dict], campaign: Campaign, criteria: dict, today) -> dict:
    """One site with its group, research points, reasons and gaps."""
    unused = {
        f"{f['field']} checked on {f['checked_on']}, after the day of the ranking"
        for f in facts
        if f["checked_on"] > today
    }
    facts = [f for f in facts if f["checked_on"] <= today]
    settings = campaign.as_settings()
    low, high = settings["min_employees_at_site"], settings["max_employees_at_site"]
    km, in_range = _place(item, facts, campaign)
    staff = _headcount(facts, low, high)
    contact = _contact(facts, criteria)
    authority = _authority(facts, contact["person"])
    current, announced, stale = _signals(
        facts, settings["signal_types"], signal_age_limits(settings), today
    )
    canteen, attendance = _value(facts, "canteen"), _value(facts, "attendance")
    gap = "yes" if canteen == "no" or _value(facts, "lunch_gap") == "yes" else "unknown"
    sourced = [f["value"] for f in facts if f["field"] == "address" and f["scope"] == "site"]
    address = any(_same_address(item, text) for text in sourced)
    if sourced and not address:
        unused.add("address differs from the candidate's street, house number or town")

    rejected, review = [], []
    if item.status in OUT:
        rejected.append(f"Not a separate target employer: {Candidate.Status(item.status).label}")
    if item.industry and item.industry not in settings["industries"]:
        rejected.append(f"Industry '{item.industry}' is not in the campaign")
    if in_range == "no":
        rejected.append(f"{km} km is outside the {campaign.radius_km} km radius")
    if staff["verdict"] == "outside range":
        rejected.append(f"{staff['staff']} staff here is outside {low} to {high or 'no maximum'}")
    if in_range == "unresolved":
        review.append("Distance is not resolved")
    if staff["verdict"] == "conflict":
        review.append(f"Headcount {staff['staff']} does not clearly meet the minimum of {low}")
    if staff["verdict"] == "unproven":
        review.append(
            f"{staff['staff']} staff is a company total without proof of a single workplace"
        )
    persona_contact = _fits_persona(facts, settings["persona"], criteria)
    ready_contact = bool(contact["person"]) and contact["kind"] in criteria["ready_contact_kinds"]
    ready_contact = ready_contact or persona_contact
    gaps = [
        name
        for name, missing in (
            ("industry", not item.industry),
            ("site headcount", staff["verdict"] == "missing"),
            ("address on a source page", not address),
            ("named HR, office or facilities contact", not ready_contact),
        )
        if missing
    ]
    if rejected:
        group = "rejected"
    elif review:
        group = "review"
    else:
        group = "incomplete" if gaps else "ready"

    points, share = criteria["points"], criteria["confidence_share"].get(staff["confidence"], 0.0)
    signal_share = min(len(current) / criteria["signals_for_full_points"], 1)
    parts = {
        "headcount": points["headcount"] * (share if staff["verdict"] == "pass" else 0),
        "local_contact": points["local_contact"] * contact["share"],
        "current_signal": points["current_signal"] * signal_share,
        "lunch_gap": points["lunch_gap"] * (gap == "yes"),
        "attendance": points["attendance"] * (attendance == "yes"),
        "address": points["address"] * address,
        "documented canteen": criteria["documented_canteen_points"]
        * (canteen == "yes" and gap != "yes"),
    }
    missing = [
        *gaps,
        *(["canteen status"] if canteen in ("unknown", "conflict") else []),
        *(["lunch gap"] if gap != "yes" else []),
        *(["on-site attendance"] if attendance != "yes" else []),
        *(["current signal"] if not current else []),
        *(["buyer authority"] if authority != "evidence on file" else []),
    ]
    reasons = [f"{staff['staff']} staff ({staff['confidence']} confidence)"] if share else []
    if contact["role"]:
        label = "named contact" if contact["person"] else "role without a name"
        reasons.append(f"{label}: {contact['role']} ({contact['contact_scope']})")
    reasons += [
        f"current signal: {kind}, {f['event_date'] or f'listed on {f["checked_on"]}'}"
        for kind, f in current.items()
    ]
    reasons += [
        f"announcement only: {kind}, reported on {f['reported_on']}, day of the move unknown"
        for kind, f in announced.items()
    ]
    if gap == "yes":
        reasons.append("documented lunch gap")
    if canteen == "yes":
        reasons.append("lower priority: a canteen is documented")
    return {
        "site_id": item.candidate_id,
        "company": item.name,
        "website": item.website,
        "address": item.address,
        "city": item.city,
        "industry": item.industry,
        "distance_km": km,
        "group": group,
        "research_points": round(sum(parts.values()), 2),
        "points_by_part": "; ".join(f"{k} {v:g}" for k, v in parts.items() if v),
        **{k: v for k, v in staff.items() if k != "verdict"},
        **{k: v for k, v in contact.items() if k != "share"},
        "canteen": canteen,
        "lunch_gap": gap,
        "attendance": attendance,
        "signals": "; ".join(current),
        "signals_automatic": "; ".join(k for k, f in current.items() if f["method"] == "automatic"),
        "announcements": "; ".join(
            f"{k}, reported on {f['reported_on']}" for k, f in announced.items()
        ),
        "announcements_automatic": "; ".join(
            k for k, f in announced.items() if f["method"] == "automatic"
        ),
        "signals_not_current": "; ".join(stale),
        "facts_not_used": "; ".join(sorted(unused)),
        "buyer_authority": authority,
        "persona_contact": "yes" if persona_contact else "no",
        "reasons": "; ".join(reasons),
        "missing": "; ".join(missing),
        "problems": "; ".join([*rejected, *review]),
        **_fit_and_evidence(facts, staff, canteen, gap, attendance, current, persona_contact),
    }


def _fit_and_evidence(facts, staff, canteen, gap, attendance, current, persona_contact) -> dict:
    """How well the place fits, and how well that is known. One number would hide which is weak."""
    lunch = "yes" if gap == "yes" else "no" if canteen == "yes" else "unknown"
    size = {"pass": "yes", "outside range": "no"}.get(staff["verdict"], "unknown")
    answers = {
        "size": size,
        "lunch need": lunch,
        "office days": attendance if attendance in ("yes", "no") else "unknown",
        "contact for the persona": "yes" if persona_contact else "unknown",
        "current signal": "yes" if current else "unknown",
    }
    known = sum(answer != "unknown" for answer in answers.values())
    pages = len({f["source_url"] for f in facts})
    return {
        "fit": "; ".join(f"{name}: {answer}" for name, answer in answers.items()),
        "evidence_quality": f"{known} of {len(answers)} known; headcount "
        f"{staff['confidence'] or 'missing'}; {pages} source pages",
    }


def build_shortlist(
    campaign: Campaign, facts: dict[str, list[dict]], criteria: dict, today: dt.date
) -> list[dict]:
    """Every candidate once, best first. Equal points are ordered by gaps, then by identifier."""
    rows = [
        assess(c, facts.get(c.candidate_id, []), campaign, criteria, today)
        for c in candidates_of(campaign)
    ]
    order = {"ready": 0, "incomplete": 1, "review": 2, "rejected": 3}
    rows.sort(
        key=lambda r: (
            order[r["group"]],
            -r["research_points"],
            len(r["missing"].split("; ")),
            r["site_id"],
        )
    )
    return [{"research_rank": rank, **row} for rank, row in enumerate(rows, start=1)]


def summary(campaign: Campaign, rows: list[dict], top: int, rejections: int) -> dict:
    """Counts and reasons without names of people. Fit and leads stay apart from research."""
    live = [r for r in rows if r["group"] != "rejected"]
    ids = {r["site_id"]: r for r in rows}
    runs = CampaignRun.objects.filter(campaign=campaign, data_class=DataClass.RESEARCH)
    scored = next((r for r in runs if same_place(r.settings["city"], campaign.city)), None)
    results = list(ScoreResult.objects.filter(run=scored)) if scored else []
    automatic = Counter(k for r in live for k in r["signals_automatic"].split("; ") if k)
    announced = Counter(k for r in live for k in r["announcements_automatic"].split("; ") if k)
    every = Counter(k for r in live for k in r["signals"].split("; ") if k)
    return {
        "candidates": len(rows),
        "groups": dict(sorted(Counter(r["group"] for r in rows).items())),
        "research_ready": sum(r["group"] == "ready" for r in rows),
        "with_ready_contact": sum("named HR" not in r["missing"] for r in live),
        "lunch_gap_documented": sum(r["lunch_gap"] == "yes" for r in live),
        "canteen": dict(sorted(Counter(r["canteen"] for r in live).items())),
        "buyer_authority_documented": sum(r["buyer_authority"] == "evidence on file" for r in live),
        "current_signals_automatic": dict(sorted(automatic.items())),
        "current_signals_all": dict(sorted(every.items())),
        "announcements_automatic": dict(sorted(announced.items())),
        "crm_rows_in_latest_run": len(results),
        "crm_rows_not_in_shortlist": {
            r.site_ref: ids[r.site_ref]["problems"] if r.site_ref in ids else "not a candidate"
            for r in sorted(results, key=lambda r: r.site_ref)
            if r.site_ref not in ids or ids[r.site_ref]["group"] == "rejected"
        },
        "official_fit_eligible": sum(r.eligibility == "eligible" for r in results),
        "official_qualified_leads": sum(r.qualified for r in results),
        "verified_evidence_rows": Evidence.objects.filter(
            site__data_class=DataClass.RESEARCH, confidence=Evidence.Confidence.VERIFIED
        ).count(),
        "top": [
            {k: r[k] for k in ("research_rank", "company", "research_points", "reasons", "missing")}
            for r in rows
            if r["group"] == "ready"
        ][:top],
        "rejections": [
            {"company": r["company"], "reason": r["problems"]}
            for r in rows
            if r["group"] == "rejected"
        ][:rejections],
    }
