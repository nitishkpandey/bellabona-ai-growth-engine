"""Reading a list of chosen pages, with the web replaced."""

import csv
import json

import pytest
from django.core.management import CommandError, call_command

from crm.models import Contact, Evidence
from engines.lead_engine.sources import SourceListProblem, check_sources, read_sources
from engines.lead_engine.targets import import_targets
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract  # noqa: F401
from tests.integration.test_targets import HOME, path, row  # noqa: F401

JOB = HOME + "jobs/hr"
PDF = HOME + "bericht.pdf"
PAGES = {
    JOB: "<p>HR Manager (m/w/d) Nürnberg</p><p>Erika Beispiel</p><p>Personalreferentin</p>"
    "<p>Kostenloses Essen in unserer Kantine in Nürnberg</p>",
}


def source(run, url=JOB, **changes):
    return {
        "employer_id": run.sample["ids"][0],
        "url": url,
        "source_type": "job",
        "found_by": "search",
        "text_file": "",
        "checked_on": "2026-12-27",
        **changes,
    }


@pytest.fixture
def run(campaign, path):  # noqa: F811
    return import_targets(campaign, [row()], path)


def test_findings_keep_source_and_stay_out_of_the_crm(run, tmp_path):
    before = Evidence.objects.count()
    pages, findings = check_sources([source(run)], FakeWeb(PAGES), tmp_path)
    assert pages[0]["outcome"] == "read" and pages[0]["method"] == "automatic"
    facts = {(f["field"], f["value"], f["scope"]) for f in findings}
    assert ("canteen", "yes", "city") in facts
    assert ("signal", "office_or_hr_vacancy", "city") in facts
    assert ("contact_role", "Personalreferentin", "unspecified") in facts
    assert {f["review_status"] for f in findings} == {"not reviewed"}
    assert "Erika" not in json.dumps(findings)
    assert (Evidence.objects.count(), Contact.objects.count()) == (before, 0)


def test_local_text_of_a_pdf_gives_the_page_number(run, tmp_path):
    (tmp_path / "bericht.txt").write_text(
        "Deckblatt\fRund 774 Mitarbei-\ntende arbeiten am\nStandort Nürnberg.", encoding="utf-8"
    )
    rows = [source(run, PDF, source_type="report", text_file="bericht.txt")]
    pages, findings = check_sources(rows, FakeWeb({}), tmp_path)
    assert pages[0]["method"] == "local text of a PDF"
    assert [(f["value"], f["scope"], f["precision"], f["page"]) for f in findings] == [
        ("774", "site", "about", 2)
    ]


def test_failures_and_forbidden_pages_are_reported(run, tmp_path):
    ban = {JOB: "<p>Automatisiertes Auslesen (Scraping) ist untersagt.</p><p>Kantine</p>"}
    pages, findings = check_sources(
        [source(run), source(run, HOME + "missing")], FakeWeb(ban), tmp_path
    )
    assert pages[0]["outcome"] == "Terms forbid automated use, nothing was kept"
    assert pages[1]["outcome"] != "read"
    assert findings == []


@pytest.mark.parametrize(
    "change",
    [
        {"employer_id": "target-unknown"},
        {"url": ""},
        {"source_type": "rumour"},
        {"text_file": "../secret.txt"},
        {"text_file": "a.txt", "checked_on": "yesterday"},
    ],
)
def test_unusable_rows_are_refused(run, tmp_path, change):
    with pytest.raises(SourceListProblem, match="Row 1"):
        check_sources([source(run, **change)], FakeWeb(PAGES), tmp_path)


def test_command_writes_private_files_and_never_replaces_them(run, tmp_path, settings, monkeypatch):
    settings.VAR_DIR = tmp_path
    name = "discovery.management.commands.check_sources.Fetcher"
    monkeypatch.setattr(name, lambda *args: FakeWeb(PAGES))
    listed = tmp_path / "sources.csv"
    with listed.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(source(run)))
        writer.writeheader()
        writer.writerow(source(run))
    assert read_sources(listed)[0]["url"] == JOB
    call_command("check_sources", str(listed), folder="new")
    made = {p.name: p.stat().st_mode & 0o777 for p in (tmp_path / "new").glob("direct_*")}
    assert set(made) == {"direct_pages.csv", "direct_findings.csv"}
    assert set(made.values()) == {0o600}
    with pytest.raises(CommandError, match="already"):
        call_command("check_sources", str(listed), folder="new")


def test_a_third_party_page_counts_only_where_it_names_the_employer(run, tmp_path):
    page = (
        "<p>In Nürnberg arbeiten 320.595 Beschäftigte.</p>"
        "<p>Mehr als 1.000 Beschäftigte am Standort Nürnberg haben Alpha und Beta.</p>"
    )
    rows = [source(run, source_type="third_party")]
    _, findings = check_sources(rows, FakeWeb({JOB: page}), tmp_path)
    # Another publisher's "Standort Nürnberg" is the city, not one building.
    assert [(f["value"], f["scope"], f["precision"]) for f in findings] == [
        ("1000", "city", "at least")
    ]
