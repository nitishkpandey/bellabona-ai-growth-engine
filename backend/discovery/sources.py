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

from . import extract
from .matching import mentions
from .models import Candidate
from .web import Skipped, base_domain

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
FORBIDDEN = "Terms forbid automated use, nothing was kept"


class SourceListProblem(Exception):
    """The list cannot be used as it is."""


def read_sources(path: Path) -> list[dict]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))
    except (OSError, UnicodeError) as error:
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


def _texts(row: dict, fetcher, folder: Path) -> tuple[list[str], dt.date]:
    """The pages of a local text copy, separated by form feeds, or one web page."""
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
        return joined.split("\f"), dt.date.fromisoformat(row["checked_on"])
    page = fetcher.get(row["url"])
    text = extract.page_text(page.text)
    if extract.forbids_automation(text):
        fetcher.forget([page.url])
        raise Skipped(FORBIDDEN)
    return [text], dt.date.fromtimestamp(page.retrieved_at)


def _facts(text: str, city: str, kind: str, read_on: dt.date):
    """Yield field, value, scope, precision, event date and quote."""
    for c in extract.staff_claims(text, city, read_on):
        yield "staff", str(c.value), c.scope, extract.precision(c.quote, c.value), None, c.quote
    for r in extract.staff_ranges(text, city, read_on):
        yield "staff_range", str(r), r.scope, "range", None, r.quote
    answer, quotes = extract.canteen(text, city)
    if answer != "unknown":
        yield "canteen", answer, "city", "", None, " / ".join(quotes)
    for note in extract.meal_notes(text, city):
        yield "meal_note", note.value, note.scope, "", None, note.excerpt
    if contact := extract.staff_contact(text):
        yield (
            "contact_role",
            extract.bare_role(contact[1]),
            "unspecified",
            "",
            None,
            "Name left out",
        )
    for s in extract.signals(text, city, kind, read_on):
        yield "signal", s.type, s.scope, "", s.event_date, s.excerpt
    for s in extract.past_or_planned(text, city, kind, read_on):
        yield "not_current", f"{s.type}: {s.reason}", s.scope, "", s.event_date, s.excerpt


def check_sources(rows: list[dict], fetcher, folder: Path) -> tuple[list[dict], list[dict]]:
    """Return one line per page and one per finding."""
    known = _checked(rows, folder)

    def read(row):
        try:
            return _texts(row, fetcher, folder)
        except Skipped as reason:
            return str(reason)

    with ThreadPoolExecutor(max_workers=3) as pool:  # The fetcher paces each domain.
        results = list(pool.map(read, rows))
    banned = {
        base_domain(r["url"]) for r, got in zip(rows, results, strict=True) if got == FORBIDDEN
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
        if base_domain(row["url"]) in banned:
            fetcher.forget([row["url"]])
            result = FORBIDDEN
        failed = isinstance(result, str)
        pages.append({**base, "outcome": result if failed else "read", "findings": 0})
        if failed:
            continue
        texts, read_on = result
        seen = set()
        for number, text in enumerate(texts, start=1):
            for name, value, scope, exact, event, quote in _facts(
                text, employer.city, KINDS[row["source_type"]], read_on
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
                        "page": number if row.get("text_file") else "",
                        "quote": extract.redact(quote)[:400],
                        "checked_on": str(read_on),
                        "review_status": "not reviewed",
                    }
                )
        pages[-1]["findings"] = len(seen)
    return pages, findings
