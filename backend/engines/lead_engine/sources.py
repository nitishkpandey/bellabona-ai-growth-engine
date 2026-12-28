"""Read chosen pages about known employers, one row per page, with the shared extractor.

A person or a search supplies the addresses. Nothing here is saved to the CRM: findings go to a
private file for review. Names of people are cut where they are recognised, so review the quotes
before passing them on. A ban on one page covers every listed page of that domain.
"""

import csv
import datetime as dt
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from discovery.models import Candidate
from engines.lead_engine import canteen, decision_makers, headcount, signals
from engines.lead_engine.deduplication import mentions
from engines.lead_engine.signals import VACANCY, signal_age_limits
from integrations.scraping.web import Skipped, base_domain

from . import extract

KINDS = {  # Kind of source, and the page kind that the extractor expects.
    "job": "career",
    "benefits": "career",
    "career": "career",
    "press": "news",
    "location": "location",
    "about": "about",
    "report": "about",
    "third_party": "about",  # Written by somebody else, often about many employers.
}
ARTICLES = ("press", "third_party")  # Only news has a date that says when something happened.
OWN_PAGES = set(KINDS) - {"third_party"}
FORBIDDEN = "Terms forbid automated use, nothing was kept"


class SourceListProblem(Exception):
    """The list cannot be used as it is."""


def read_sources(path: Path) -> list[dict]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise SourceListProblem(f"Cannot read {path.name}: {type(error).__name__}") from error


def _checked(rows: list[dict], folder: Path) -> dict[str, Candidate]:
    known = {c.candidate_id: c for c in Candidate.objects.filter(candidate_id__startswith="target")}
    for number, row in enumerate(rows, start=1):
        problem = ""
        if row.get("employer_id") not in known:
            problem = "unknown employer_id"
        elif not (row.get("url") or "").strip():
            problem = "no url"
        elif row.get("source_type") not in KINDS:
            problem = f"source_type is not one of {', '.join(KINDS)}"
        elif name := row.get("text_file"):
            if Path(name).name != name or not (folder / name).is_file():
                problem = "text_file is not a file next to the list"
            try:
                dt.date.fromisoformat(row.get("checked_on") or "")
            except ValueError:
                problem = problem or "a text_file needs checked_on as YYYY-MM-DD"
        if problem:
            raise SourceListProblem(f"Row {number}: {problem}")
    return known


def _domain(url: str) -> str:
    """Empty for an address that is not usable. Such a row was skipped with the reason."""
    try:
        return base_domain(url)
    except ValueError:
        return ""


def _texts(row: dict, fetcher, folder: Path) -> tuple[list[str], dt.date, dt.date | None]:
    """The pages of a local text copy or one web page, the day of reading and an article's date."""
    if name := row.get("text_file"):
        try:
            text = (folder / name).read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise Skipped("Text copy is not UTF-8") from error
        # Lines of a PDF end anywhere, also inside a sentence or a word.
        joined = re.sub(
            r"[^\S\f]*\n[^\S\f]*", " ", re.sub(r"(?<=[a-zäöüß])-\n(?=[a-zäöüß])", "", text)
        )
        if extract.forbids_automation(joined):
            raise Skipped(FORBIDDEN)
        return joined.split("\f"), dt.date.fromisoformat(row["checked_on"]), None
    page = fetcher.get(row["url"])
    text = extract.page_text(page.text)
    if extract.forbids_automation(text):
        fetcher.forget([page.url])
        raise Skipped(FORBIDDEN)
    published = extract.published_on(page.text) if row["source_type"] in ARTICLES else None
    return [text], dt.date.fromtimestamp(page.retrieved_at), published


def _facts(text: str, city: str, kind: str, read_on: dt.date, limits: dict, published, staffing):
    """Yield field, value, scope, precision, dates of the event and of the article, and quote."""
    for c in headcount.staff_claims(text, city, read_on):
        yield (
            "staff",
            str(c.value),
            c.scope,
            headcount.precision(c.quote, c.value),
            None,
            None,
            c.quote,
        )
    for r in headcount.staff_ranges(text, city, read_on):
        yield "staff_range", str(r), r.scope, "range", None, None, r.quote
    answer, quotes = canteen.canteen(text, city)
    if answer != "unknown":
        yield "canteen", answer, "city", "", None, None, " / ".join(quotes)
    for note in canteen.meal_notes(text, city):
        yield "meal_note", note.value, note.scope, "", None, None, note.excerpt
    if contact := decision_makers.staff_contact(text):
        yield (
            "contact_role",
            decision_makers.bare_role(contact[1]),
            "unspecified",
            "",
            None,
            None,
            "Name left out",
        )
    for s in signals.judged_signals(text, city, kind, read_on, limits, published):
        # A staffing firm's adverts may be for its clients, so they say nothing about its own site.
        reason = s.reason or ("staffing firm" if staffing and s.type == VACANCY else "")
        name, value = ("not_current", f"{s.type}: {reason}") if reason else ("signal", s.type)
        yield name, value, s.scope, "", s.event_date, s.reported_on, s.excerpt


def check_sources(
    rows: list[dict], fetcher, folder: Path, settings: dict | None = None
) -> tuple[list[dict], list[dict]]:
    """Return one line per page and one per finding."""
    known, limits = _checked(rows, folder), signal_age_limits(settings or {})

    def read(row):
        try:
            return _texts(row, fetcher, folder)
        except Skipped as reason:
            return str(reason)

    with ThreadPoolExecutor(max_workers=3) as pool:  # The fetcher paces each domain.
        results = list(pool.map(read, rows))
    banned = {_domain(r["url"]) for r, got in zip(rows, results, strict=True) if got == FORBIDDEN}
    staffing = {
        r["employer_id"]
        for r, got in zip(rows, results, strict=True)
        if not isinstance(got, str) and r["source_type"] in OWN_PAGES
        if any(extract.is_staffing_firm(text) for text in got[0])
    }
    pages, findings = [], []
    for row, result in zip(rows, results, strict=True):
        employer = known[row["employer_id"]]
        base = {
            "employer_id": row["employer_id"],
            "company": employer.name,
            "url": row["url"],
            "source_type": row["source_type"],
            "found_by": row.get("found_by", ""),
            "method": "local text of a PDF" if row.get("text_file") else "automatic",
        }
        if _domain(row["url"]) in banned:
            fetcher.forget([row["url"]])
            result = FORBIDDEN
        if isinstance(result, str):
            pages.append({**base, "outcome": result, "findings": 0})
            continue
        pages.append({**base, "outcome": "read", "findings": 0})
        texts, read_on, published = result
        seen = set()
        for number, text in enumerate(texts, start=1):
            for name, value, scope, exact, event, reported, quote in _facts(
                text,
                employer.city,
                KINDS[row["source_type"]],
                read_on,
                limits,
                published,
                row["employer_id"] in staffing,
            ):
                if row["source_type"] == "third_party":
                    if not any(mentions(quote, n) for n in re.split(r"[/()]", employer.name) if n):
                        continue
                    scope = "city" if scope == "site" else scope
                if (name, value, scope, quote) in seen:
                    continue
                seen.add((name, value, scope, quote))
                findings.append(
                    {
                        **base,
                        "field": name,
                        "value": value,
                        "scope": scope,
                        "precision": exact,
                        "event_date": str(event or ""),
                        "reported_on": str(reported or ""),
                        "page": number if row.get("text_file") else "",
                        "quote": decision_makers.redact(quote)[:400],
                        "checked_on": str(read_on),
                        "review_status": "not reviewed",
                    }
                )
        pages[-1]["findings"] = len(seen)
    return pages, findings
