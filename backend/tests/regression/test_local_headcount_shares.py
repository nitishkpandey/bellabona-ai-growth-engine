"""Defects found by the independent review of the milestone 2B follow-up."""

from datetime import date

import pytest

from crm.models import Evidence, Site
from engines.lead_engine.decision_makers import redact
from engines.lead_engine.headcount import is_minimum, staff_claims, staff_ranges
from engines.lead_engine.signals import past_or_planned, signals
from engines.lead_engine.sources import FORBIDDEN, check_sources
from engines.lead_engine.targets import import_targets
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract  # noqa: F401
from tests.integration.test_sources import JOB, PDF, run, source  # noqa: F401
from tests.integration.test_targets import HOME, path, row  # noqa: F401

CITY = "Nürnberg"
TODAY = date(2026, 12, 27)


@pytest.mark.parametrize(
    ("share", "expected"),
    [
        ("davon rund 80 am Standort Nürnberg", [80]),
        ("davon über 80 in Nürnberg", [80]),
        ("davon arbeiten 80 in Nürnberg", [80]),
        ("darunter 80 in Nürnberg", [80]),
        ("davon 80 bis 120 in Nürnberg", []),
        ("davon bis zu 80 in Nürnberg", []),
        ("davon 80 in Fertigung und 20 in Verwaltung, alle in Nürnberg", []),
        ("davon die meisten in Nürnberg", []),
    ],
)
def test_a_total_with_a_local_share_is_never_local(share, expected):
    claims = staff_claims(f"Wir haben 500 Mitarbeitende, {share}.", CITY, TODAY)
    assert [c.value for c in claims if c.scope in ("site", "city")] == expected
    assert [c.scope for c in claims if c.value == 500] == ["group"]


def test_an_english_share_is_the_local_figure():
    for share in ("80 of them in Nuremberg", "of whom 80 work in Nuremberg"):
        claims = staff_claims(f"We have 500 employees, {share}.", CITY, TODAY)
        assert [c.value for c in claims if c.scope == "city"] == [80]


def test_a_local_range_within_a_total_stays_a_range():
    text = "Wir haben 500 Mitarbeitende, davon 80 bis 120 in Nürnberg."
    assert [(str(r), r.scope) for r in staff_ranges(text, CITY, TODAY)] == [("80-120", "city")]


@pytest.mark.parametrize("numbers", ["1 & 2", "1.2", "1 und 2", "1; 2"])
def test_joined_house_numbers_are_another_place(campaign, path, numbers):  # noqa: F811
    import_targets(campaign, [row(address=f"Testweg {numbers}"), row(address="Testweg 12")], path)
    assert Site.objects.count() == 2


def test_an_edited_address_never_shares_an_identifier(campaign, path):  # noqa: F811
    import_targets(campaign, [row(address="Teststr. 1")], path)
    Site.objects.update(address="Teststr. 2")
    import_targets(campaign, [row(address="Teststr. 1"), row(address="Teststr. 2")], path)
    assert Site.objects.count() == 2
    edited = Site.objects.get(address="Teststr. 2")
    assert edited.site_id == "target-alpha-gmbh-teststr-1"
    other = Site.objects.get(address="Teststr. 1")
    assert set(Evidence.objects.filter(site=other).values_list("value", flat=True)) == {
        "Teststr. 1"
    }


class TestAdverts:
    @pytest.mark.parametrize("end", ["Bewerbungsfrist 01.04.2023", "Stelle bereits besetzt"])
    def test_a_repeated_title_does_not_hide_the_end(self, end):
        title = "HR Manager (m/w/d) Nürnberg"
        for first in (title, f"Stellenangebot {title} bei Alpha"):
            text = f"{first}\n{title}\nVollzeit\nUnbefristet\n{end}"
            assert signals(text, CITY, "career", TODAY) == []

    def test_an_english_deadline_is_read(self):
        text = "HR Manager (m/f/d) Nuremberg\nClosing date: 1 March 2026"
        assert signals(text, CITY, "career", TODAY) == []
        assert len(signals(text.replace("2026", "2027"), CITY, "career", TODAY)) == 1

    def test_a_period_ends_with_its_last_day(self):
        text = "HR Manager (m/w/d) Nürnberg\nBewerbungsfrist: 01.12.2026 bis 31.01.2027"
        assert len(signals(text, CITY, "career", TODAY)) == 1


@pytest.mark.parametrize(
    ("words", "high"),
    [
        ("weniger als 100", 100),
        ("unter 100", 100),
        ("bis 100", 100),
        ("80 bis ca. 100", 100),
        ("80 bis rund 100", 100),
    ],
)
def test_other_upper_bounds_are_not_points(words, high):
    text = f"Am Standort Nürnberg arbeiten {words} Mitarbeitende."
    assert staff_claims(text, CITY, TODAY) == []
    assert [r.high for r in staff_ranges(text, CITY, TODAY)] == [high]


def test_other_lower_bounds():
    assert is_minimum("at least 100 employees", 100)


class TestMoves:
    @pytest.mark.parametrize(
        "text",
        [
            "Wir haben beschlossen, dass in Nürnberg ein neues Büro eröffnet wird.",
            "Wir haben beschlossen, dass in Nürnberg ein neues Büro eröffnet werden soll.",
            "Der Umzug in unser neues Büro in Nürnberg wurde auf unbestimmte Zeit verschoben.",
            "Am 10.12.2026 wurde beschlossen, 2030 ein neues Büro in Nürnberg zu eröffnen.",
        ],
    )
    def test_plans_and_postponed_moves_are_not_signals(self, text):
        assert signals(text, CITY, "news", TODAY) == []
        assert [n.reason for n in past_or_planned(text, CITY, "news", TODAY)] == ["planned"]

    @pytest.mark.parametrize(
        "text",
        [
            "Am 10.12.2026 eröffneten wir unser neues Büro in Nürnberg, Mietvertrag bis 2036.",
            "Am 10.12.2026 bezogen wir unser neues Büro in Nürnberg, Mietvertrag bis 2036.",
        ],
    )
    def test_simple_past_is_done(self, text):
        assert len(signals(text, CITY, "news", TODAY)) == 1


class TestPrivacyAndTerms:
    @pytest.mark.parametrize(
        "line",
        [
            "Erika Beispiel | HR Manager | erika.beispiel@example.de",
            "Erika Beispiel, HR Manager, Vertretung Max Muster",
        ],
    )
    def test_only_the_role_is_written(self, run, tmp_path, line):  # noqa: F811
        _, found = check_sources([source(run)], FakeWeb({JOB: f"<p>{line}</p>"}), tmp_path)
        assert [f["value"] for f in found if f["field"] == "contact_role"] == ["HR Manager"]
        assert not any(w in str(found) for w in ("Erika", "erika", "Muster"))

    def test_quoted_speaker_is_removed(self):
        text = "Wir haben eine eigene Kantine in Nürnberg, so Erika Beispiel."
        assert "Beispiel" not in redact(text)

    def test_a_ban_covers_text_copies_and_the_whole_domain(self, run, tmp_path):  # noqa: F811
        (tmp_path / "a.txt").write_text(
            "Automatisiertes Auslesen (Scraping) ist untersagt. Eigene Kantine in Nürnberg.",
            encoding="utf-8",
        )
        rows = [source(run, PDF, source_type="report", text_file="a.txt"), source(run)]
        page = {JOB: "<p>Unsere Kantine in Nürnberg</p>"}
        pages, found = check_sources(rows, FakeWeb(page), tmp_path)
        assert [p["outcome"] for p in pages] == [FORBIDDEN, FORBIDDEN]
        assert found == []

    def test_unreadable_text_copy_does_not_end_the_run(self, run, tmp_path):  # noqa: F811
        (tmp_path / "a.txt").write_bytes(b"\xff\xfe\xfa")
        rows = [source(run, PDF, text_file="a.txt"), source(run)]
        page = {JOB: "<p>Unsere Kantine in Nürnberg</p>"}
        pages, found = check_sources(rows, FakeWeb(page), tmp_path)
        assert [p["outcome"] for p in pages] == ["Text copy is not UTF-8", "read"]
        assert found
