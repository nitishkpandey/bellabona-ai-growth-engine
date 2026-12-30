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
from crm.examples import without_examples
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

from .german_text import NUMBER, other_cities, sentences
from .reasons import WEIGHTS, explain
from .sources import OWN_PAGES
from .targets import _place as address_form

CRITERIA = Path(__file__).parent / "research_ranking.json"
FIELDS = ("site_staff", "address", "contact", "buyer_authority", "canteen", "lunch_gap")
FIELDS += ("attendance", "signal", "distance_km", "single_workplace", "closed")
SCOPES = {"site", "company", "city", "group"}
COLUMNS = ("site_id", "field", "value", "scope", "source_url", "excerpt", "event_date")
COLUMNS += ("checked_on", "method")
LOCAL = ("site", "company")
LEGAL_NOTICE = r"impressum|imprint|legal-?notice"
STREET_KIND = r"(?:str|platz|weg|allee|ring|gasse|road)"
STREET = rf"[\w-]+\.?\s+\d|[\w-]+\s+{STREET_KIND}"
# "Around 150 people at our site in X" is about X, whatever address the page is filed under.
WORKPLACE = re.compile(
    r"\b(?:standort(?:en?)?|werke?|niederlassung(?:en)?|büros?|(?:firmen|haupt)?sitz|zentrale"
    r"|sites?|offices?|plants?"
    # After "at", a word with a number behind it is a street.
    r"|headquarters)\b[^.;,]{0,12}?\b(?:in |at (?!" + STREET + r"))(?P<town>(?-i:[A-ZÄÖÜ])[\w-]+)",
    re.I,
)
# Areas, not towns. A headcount for one of them says nothing against this office.
AREA = re.compile(
    r".*(?:land|franken|bayern|sachsen|hessen|pfalz|thüringen|brandenburg|westfalen|württemberg"
    r"|holstein|vorpommern|gebiet|region)|germany|bavaria|europa|europe|österreich|schweiz|nrw|the",
    re.I,
)
CAPITAL = r"[A-ZÄÖÜ][\w-]+"
# "in A und B", "in A, B und C" or "our A and B offices".
TOWN_LIST = re.compile(
    r"(?P<before>\b(?:in|at|auf|across|our|standorte[nr]?)\s+)?"
    rf"(?-i:(?P<towns>{CAPITAL}(?:,\s+{CAPITAL})*\s*(?:\b(?:und|and|sowie)\b|&|/)\s*{CAPITAL}))",
    re.I,
)
# "Standort A", "In A arbeiten" or "the A site".
OFFICE_NAME = re.compile(
    rf"\b(?:Standort(?:en?)?|Niederlassung(?:en)?|Werke?|Büros?)\s+({CAPITAL})"
    rf"|\b[Ii]n\s+({CAPITAL})\s+(?:arbeite|beschäftig|sind\b|haben\b|work|employ|we\b)"
    rf"|\b[Tt]he\s+({CAPITAL})\s+(?:sites?|offices?|plants?|branch)\b"
)
# "in A bei B" is A. Where the customers are or the company began is not where people work.
BESIDE = re.compile(rf"(\b(?:[Ii]n|[Aa]t|Standort)\s+{CAPITAL})\s+(?:bei|near|nahe)\s+\S+")
NOT_THE_PLACE = re.compile(
    r"\b(?:kunden|clients|customers|gegründet|founded)(?:\s+\d{4})?\s+in\s+\S+", re.I
)
SEVERAL_SITES = re.compile(
    r"\b(?:\d+|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|mehreren|beiden|allen|two"
    r"|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|all|both)\s+(?:standorte|niederlassungen|werken|locations|offices|sites|plants)",
    re.I,
)
# The staff of several offices move into this one.
JOINED = re.compile(r"zusammenge|vereint|unter einem dach|under one roof|brought together", re.I)
EVERYWHERE = re.compile(
    r"\b(?:\w+weit|worldwide|globally|(?:nation|company|group)-?wide"
    r"|(?:in|across|throughout)\s+(?:ganz\s+)?(?:deutschland|germany|europa|europe))\b",
    re.I,
)
TOTAL = re.compile(r"\b(?:insgesamt|gesamt\w*|(?:in )?total|overall|altogether)\b", re.I)
CLAUSE = re.compile(r",\s+|\s[–|-]\s|\b(?:und|and|sowie|while|während)\b")
# German writes every noun like a name: "in Produktion", "Mitarbeiter: 150".
NO_NAME = re.compile(
    r".*(?:ung|ion|zeit|schaft|heit|keit|ik|ment)|vertrieb|einkauf|marketing|service|support|it"
    r"|research|development|sales|finance|engineering|operations|montage|lager|labor|büro|werk"
    r"|voll-|teil-|schicht\w*"
    r"|mitarbeite\w+|beschäftigte\w*|angestellte\w*|standort|(?:haupt)?sitz|größe|team|summe"
    r"|employees|staff|headquarters|head|location",
    re.I,
)
STREET_NAME = re.compile(r".*(?:stra(?:ß|ss)e|str|street|platz|weg|allee|ring|gasse|park)", re.I)
NOT_PEOPLE = (
    r"(?!\s*(?:%|€|m²|-?jährig|(?:jahre|years|uhr|prozent|percent|mio|million|euro|quadratmeter"
    r"|standort|sites\b|countries|länder|nation|kunden|clients|customers)))"
)
NOT_PEOPLE = f"(?i:{NOT_PEOPLE})"
UNCLEAR = "may be for another place: the source names several"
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


def _not_from_here(fact: dict, city: str, region: str) -> str:
    """Why the quoted words do not give this figure to this office. "" if nothing says so.

    The part of the text with the figure decides. If it names no town, the ones before it do.
    Later ones may name every office there is.
    """
    text = NOT_THE_PLACE.sub(" ", BESIDE.sub(r"\1", fact["excerpt"]))
    number = f"{int(fact['value'].split('-')[-1]):,}".replace(",", "[., ]?")
    # The whole figure, with the lower end of a range.
    figure = re.compile(
        rf"(?:\b\d[\d.,]*\s*(?:-|–|bis|to)\s*)?(?<![\d.,]){number}(?![.,]?\d){NOT_PEOPLE}"
    )
    text = re.sub(r"\b(?:zwischen|between)\s+(\d[\d.,]*)\s+(?:und|and)\s+(?=\d)", r"\1-", text)
    text = re.sub(r"[.;]\s+(?=(?:Davon|Of (?:these|them|which))\b)", ", ", text)
    parts = [p for part in sentences(text) for p in re.split(r"\s*;\s*|\s/\s", part)]
    here = [n for n, part in enumerate(parts) if figure.search(part)]
    if not here:
        return _said_of_another(text, None, city, region) or ""
    answers = []
    for last in here:
        if _is_total(parts, last, figure, city):
            answers.append(UNCLEAR)
            continue
        # "Our site in A grows. 150 people work there" is about A, so earlier parts may tell.
        there = bool(re.search(r"\b(?:dort|there)\b", parts[last], re.I))
        said = [_said_of_another(parts[last], figure, city, region)]
        said += [
            _said_of_another(parts[n], None, city, region, everywhere=there)
            for n in range(last - 1, -1, -1)
        ]
        answers.append(next((answer for answer in said if answer is not None), ""))
    return "" if "" in answers else answers[0]


def _is_total(parts: list[str], last: int, figure: re.Pattern, city: str) -> bool:
    """Whether the figure counts the whole company: "150 in all, 20 of them in A"."""
    clause = next((c for c in CLAUSE.split(parts[last]) if figure.search(c)), parts[last])
    several = SEVERAL_SITES.search(clause) and not JOINED.search(clause)
    if EVERYWHERE.search(clause) or several:
        return True
    if _has_own_town(clause, city):
        return False
    ours = (c for part in parts for c in CLAUSE.split(part) if _has_own_town(c, city))
    counted = any(_figures(c, figure) for c in ours)
    return bool(counted and TOTAL.search(clause))


def _said_of_another(
    text: str, figure: re.Pattern | None, city: str, region: str, everywhere: bool = True
) -> str | None:
    """Whom these words are about: "" for this office, None if they name no town."""
    own, others = _towns(text, city, region, everywhere)
    if not own:
        return f"is for another place, {others[0]}" if others else None
    if figure is None:
        return UNCLEAR if others else ""
    # Only a clause of its own ties a figure to a town: "150 in A, 20 in B".
    clauses = CLAUSE.split(text)
    ours = [_has_own_town(clause, city) for clause in clauses]
    theirs = [_named(clause, others, city, region) for clause in clauses]
    counts = [_figures(clause, figure) for clause in clauses]
    holding = [n for n, clause in enumerate(clauses) if figure.search(clause)]
    if any(
        ours[n] and not theirs[n] and counts[n] == 1 and not _shared(clauses, theirs, counts, n)
        for n in holding
    ):
        return ""
    if any(theirs[n] and not ours[n] for n in holding):
        return f"is for another place, {next(theirs[n] for n in holding if theirs[n])[0]}"
    # Without another town, a figure beside ours is ours, unless ours has a figure already.
    alone = not others and not any(o and count for o, count in zip(ours, counts, strict=True))
    return "" if alone else UNCLEAR


def _named(clause: str, others: list[str], city: str, region: str) -> list[str]:
    """Other towns in a clause. Beside our own town, "in X" and "X: 150" name one as well."""
    found = [t for t in others if re.search(rf"\b{re.escape(t)}\b", clause)]
    for m in re.finditer(rf"\b(?:[Ii]n|[Aa]t)\s+({CAPITAL})|^\s*({CAPITAL}):", clause):
        which = m.lastindex or 0
        if not _is_own_town(clause[m.start(which) :], city):
            found.append(m[which])
    return [t for t in dict.fromkeys(found) if _is_town(t, region)]


def _shared(clauses: list[str], theirs: list, counts: list[int], n: int) -> bool:
    """Whether another town has a part in the figure of clause n, as in "in A and B work 150"."""
    if any(theirs[k] and not counts[k] for k in range(n)):
        return True
    for k in range(n + 1, len(clauses)):
        if not theirs[k] or counts[k]:
            continue
        # "and in B" or "and B" goes on with the same people. "and offices in B" does not.
        start = clauses[k].strip()
        if re.match(r"(?:in|at|am|an|im|on)\b", start, re.I) or start.startswith(theirs[k][0]):
            return True
    return False


def _figures(text: str, figure: re.Pattern) -> int:
    """How many numbers could count people. Years, postcodes and house numbers do not."""
    rest = re.sub(
        r"(?i:stra(?:ß|ss)e|str\.|street|platz|weg|allee|(?<!ee)ring|gasse|road|park)\s+\d+",
        " ",
        text,
    )
    rest, found = figure.subn(" ", rest)
    numbers = re.findall(rf"(?<!\d)(?:{NUMBER})(?!\d|[.,]\d){NOT_PEOPLE}", rest)
    return found + sum(not re.fullmatch(r"(?:19|20)\d\d|\d{5}", number) for number in numbers)


def _towns(text: str, city: str, region: str, everywhere: bool) -> tuple[bool, list[str]]:
    """Whether the text names this office's own town, and which others it names.

    Another town counts as the place of a workplace, or in one list with our own. A large city is
    known by its name, so "in" before it is enough, where the figure is or where it points to.
    """
    found = [(m["town"], text[m.start("town") :]) for m in WORKPLACE.finditer(text)]
    for m in OFFICE_NAME.finditer(text):
        which = m.lastindex or 0
        found.append((m[which], text[m.start(which) :]))
    others = [town for town, rest in found if not _is_own_town(rest, city)]
    # "at Berliner Straße 5" names a street.
    large = rf"((?i:{other_cities(city)}))(?![\s-]+(?i:{STREET_KIND}))"
    for listed in TOWN_LIST.finditer(text):
        names = re.findall(r"[\w-]+", re.sub(r"\b(?:und|and|sowie)\b", " ", listed["towns"]))
        if any(_is_own_town(name, city) for name in names):
            # Without such a word before it, only a known name in the list is surely a town.
            sure = [n for n in names if listed["before"] or re.fullmatch(large, n)]
            others += [name for name in sure if not _is_own_town(name, city)]
    if everywhere:
        before = r"\b(?:[Ii]n|[Aa]t|bei|near|nahe)\s+"
        others += [m[1] for m in re.finditer(before + large, text)]
    place = r"(?=\s+(?i:site|office|plant|branch|standort|büro|werk|niederlassung|zentrale))"
    others += [m[1] for m in re.finditer(large + place, text)]
    others = [town for town in others if _is_town(town, region)]
    return _has_own_town(text, city), list(dict.fromkeys(others))


def _is_town(name: str, region: str) -> bool:
    if any(kind.fullmatch(name) for kind in (AREA, STREET_NAME, NO_NAME)):
        return False
    if re.fullmatch(other_cities(""), name, re.I):
        return True  # "Köln" is a town, also in the region "Köln-Regbez".
    return name.casefold() not in {region.casefold(), *region.casefold().split()}


def _has_own_town(text: str, city: str) -> bool:
    return any(_is_own_town(text[m.start() :], city) for m in re.finditer(r"\b[A-ZÄÖÜ]", text))


def _is_own_town(text: str, city: str) -> bool:
    """Whether the text starts with this city, its short form or one of its districts."""
    words, own = re.findall(r"[\w-]+", text), re.findall(r"[\w-]+", city)
    # "Bad" alone says nothing, because there are many of them.
    size = 2 if own[:1] and own[0].casefold() in ("bad", "sankt", "st", "markt") else 1
    short = " ".join(own[:size])
    first = words[0].split("-")[0]
    said = (" ".join(words[: len(own)]), " ".join(words[:size]), first, first.removesuffix("er"))
    return same_place(said[0], city) or any(same_place(name, short) for name in said[1:])


def _closed(facts: list[dict], today: dt.date) -> str:
    """Whether this very office is closed: yes, no, conflict, or the day on which it will be."""
    rows = [f for f in facts if f["field"] == "closed" and f["scope"] == "site"]
    said = {f["value"].casefold() for f in rows}
    if said != {"yes"}:
        return "conflict" if said & {"yes", "unclear"} else "no"
    days = {f["latest"]: f["published"] for f in rows if f["latest"]}
    return days[min(days)] if days and min(days) > today else "yes"


def _headcount(facts: list[dict], low: int, high: int | None) -> dict:
    """Figures for the site, or a company total. The total needs proof of a single workplace."""
    rows = [f for f in facts if f["field"] == "site_staff"]
    single = _value(facts, "single_workplace", LOCAL) == "yes"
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


def _contact(facts: list[dict], persona: str, criteria: dict) -> dict:
    """The best contact for this persona, with a name first. A role alone is no contact.

    Somebody with another role earns only the smaller share: a way into the company, no buyer.
    """
    best = {"role": "", "kind": "none", "contact_scope": "", "contact_url": "", "share": 0.0}
    best["person"], best_value = "", (0.0, False, False)
    rows = [f for f in facts if f["field"] == "contact"]
    for f in sorted(rows, key=lambda f: (f["value"], f["source_url"], f.get("person", ""))):
        person = " ".join(f.get("person", "").split())
        person = person if is_person(person) else ""
        kind = contact_kind(f["value"], criteria)
        share = criteria["other_contact_share"] * (kind not in criteria["no_buyers"])
        share *= criteria["contact_scope_share"].get(f["scope"], 0.0) * bool(person)
        share = 1.0 if _fits_persona([f], persona, criteria) else share
        # Among equal shares, the one that makes the office ready for research.
        value = (share, bool(person) and kind in criteria["ready_contact_kinds"], bool(person))
        if value > best_value or not best["role"]:
            best_value = value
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


def _value(facts: list[dict], field: str, scopes: tuple[str, ...] = ("site",)) -> str:
    """The documented answer for this site, unknown, or conflict."""
    found = {f["value"] for f in facts if f["field"] == field and f["scope"] in scopes}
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


def same_address(address: str, city: str, sourced: str) -> bool:
    """Match street and house number, rejecting an explicitly different town."""

    def street(text: str) -> str:
        text = re.sub(r"[\s,|]*(?:\bDE?[- ]?)?\b\d{5}\b.*$", "", text.strip(), flags=re.I)
        return address_form(re.sub(rf"[\s,|]+{re.escape(city)}$", "", text, flags=re.I))

    town = re.search(r"\b\d{5}\b[\s,|]*(.+)$", sourced.strip())
    if town and not same_place(town[1], city):
        return False
    source_street = street(sourced)
    return bool(source_street) and source_street == street(address)


def assess(item: Candidate, facts: list[dict], campaign: Campaign, criteria: dict, today) -> dict:
    """One site with its group, research points, reasons and gaps."""
    unused = {
        f"{f['field']} checked on {f['checked_on']}, after the day of the ranking"
        for f in facts
        if f["checked_on"] > today
    }
    facts = [f for f in facts if f["checked_on"] <= today]
    settings = campaign.as_settings()
    elsewhere = [
        (f, reason)
        for f in facts
        if f["field"] == "site_staff" and f["scope"] in LOCAL
        if (reason := _not_from_here(f, item.city, campaign.region))
    ]
    unused |= {f"site_staff {f['value']} {reason}" for f, reason in elsewhere}
    facts = [f for f in facts if f not in [row for row, _ in elsewhere]]
    closed = _closed(facts, today)
    low, high = settings["min_employees_at_site"], settings["max_employees_at_site"]
    km, in_range = _place(item, facts, campaign)
    staff = _headcount(facts, low, high)
    contact = _contact(facts, settings["persona"], criteria)
    authority = _authority(facts, contact["person"])
    current, announced, stale = _signals(
        facts, settings["signal_types"], signal_age_limits(settings), today
    )
    canteen, attendance = _value(facts, "canteen"), _value(facts, "attendance")
    gap = "yes" if canteen == "no" or _value(facts, "lunch_gap") == "yes" else "unknown"
    sourced = [f["value"] for f in facts if f["field"] == "address" and f["scope"] == "site"]
    confirmed = next(
        (
            f
            for f in facts
            if f["field"] == "address"
            and f["scope"] == "site"
            and same_address(item.address, item.city, f["value"])
        ),
        None,
    )
    address = confirmed is not None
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
    if closed == "yes":
        rejected.append("This office is closed")
    if closed == "conflict":
        review.append("Sources disagree on whether this office is closed")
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

    weights, share = settings["weights"], criteria["confidence_share"].get(staff["confidence"], 0.0)
    shares = {
        "headcount": share if staff["verdict"] == "pass" else 0,
        "local_contact": contact["share"],
        "current_signal": min(len(current) / criteria["signals_for_full_points"], 1),
        "lunch_gap": gap == "yes",
        "attendance": attendance == "yes",
        "address": address,
    }
    canteen_elsewhere = canteen == "unknown" and any(
        f["field"] == "canteen" and f["value"] == "yes" for f in facts
    )
    parts = {part: weights[WEIGHTS[part]] * float(value) for part, value in shares.items()}
    # A canteen here costs what a lunch gap would earn.
    parts["documented canteen"] = -weights["lunch_gap"] * float(canteen == "yes" and gap != "yes")
    missing = [
        *gaps,
        *(["this office will close"] if closed[:1].isdigit() else []),
        *(["canteen status"] if canteen in ("unknown", "conflict") else []),
        *(["whether the company canteen is here"] if canteen_elsewhere else []),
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
        "why": explain(
            item.name,
            facts,
            parts,
            weights,
            {
                "staff": staff,
                "contact": contact,
                "signals": current,
                "canteen": canteen,
                "canteen_elsewhere": canteen_elsewhere,
                "closes": closed if closed[:1].isdigit() else "",
                "address": confirmed["source_url"] if confirmed else "",
                "attendance": attendance,
                "persona": settings["persona"],
                "persona_contact": persona_contact,
            },
        ),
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


def table(rows: list[dict]) -> list[dict]:
    """The rows for a file. The reasons with their sources belong to the saved run."""
    return [{name: value for name, value in row.items() if name != "why"} for row in rows]


def summary(campaign: Campaign, rows: list[dict], top: int, rejections: int) -> dict:
    """Counts and reasons without names of people. Fit and leads stay apart from research."""
    live = [r for r in rows if r["group"] != "rejected"]
    ids = {r["site_id"]: r for r in rows}
    runs = CampaignRun.objects.filter(campaign=campaign, data_class=DataClass.RESEARCH)
    runs = without_examples(runs, "results__site_ref")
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
        "verified_evidence_rows": without_examples(
            Evidence.objects.filter(
                site__data_class=DataClass.RESEARCH, confidence=Evidence.Confidence.VERIFIED
            ),
            "site__site_id",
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
