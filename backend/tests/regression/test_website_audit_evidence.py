"""Defects from the independent data review. Every sentence here failed before its fix."""

import csv
import datetime as dt
import io

import pytest

from crm.models import Contact, Evidence, Site
from engines.lead_engine.canteen import canteen
from engines.lead_engine.decision_makers import executive
from engines.lead_engine.discovery import choose_sample, discover
from engines.lead_engine.enrichment import audit_sample, review_csv, summary
from engines.lead_engine.headcount import staff_claims
from engines.lead_engine.signals import signals
from engines.lead_engine.verification import run_campaign
from tests.integration.test_audit import HOME, PAGES, FakeWeb, audit_of, sampled  # noqa: F401
from tests.integration.test_discovery import extract, office  # noqa: F401

CITY = "Nürnberg"
TODAY = dt.date(2026, 12, 27)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Die Muster GmbH mit Firmensitz in Nürnberg beschäftigt 900 Mitarbeiter.",
            [(900, "group")],
        ),
        ("500 Mitarbeiter an 5 Standorten, darunter Nürnberg.", [(500, "group")]),
        ("Wir suchen 3 neue Mitarbeiter für unser Büro in Nürnberg.", []),
        ("Unsere 80 Mitarbeiter in Nürnberg betreuen Kunden.", [(80, "city")]),
    ],
)
def test_staff_scope(text, expected):
    assert [(c.value, c.scope) for c in staff_claims(text, CITY)] == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Eine Kantine gibt es in Nürnberg nicht.", "unknown"),
        ("Am Standort Nürnberg haben wir keine Kernzeit, aber eine Kantine.", "unknown"),
        ("Für unsere Kunden in Nürnberg planen wir Betriebsrestaurants.", "unknown"),
        ("In Nürnberg gibt es keine eigene Kantine.", "no"),
    ],
)
def test_canteen_polarity(text, expected):
    assert canteen(text, CITY)[0] == expected


def test_vacancy_does_not_borrow_the_previous_jobs_city():
    text = "Entwickler (m/w/d)\nNürnberg\nOffice Manager (m/w/d)\nMünchen"
    assert [s.scope for s in signals(text, CITY, "career", TODAY)] == ["unspecified"]
    text = "Office Manager (m/w/d)\nMünchen\nEntwickler (m/w/d) Nürnberg"
    assert [s.scope for s in signals(text, CITY, "career", TODAY)] == ["unspecified"]


def test_written_out_date_is_kept():
    text = "Am 15. Oktober 2026 haben wir unser neues Büro in Nürnberg eröffnet."
    assert [(s.event_date, s.excerpt) for s in signals(text, CITY, "news", TODAY)] == [
        (dt.date(2026, 10, 15), text)
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Wir suchen einen neuen Büroleiter in Nürnberg.",
        "Unsere neue Standortleiterin in Nürnberg stellt sich vor.",
        "12.03.2019\nWir haben ein neues Büro in Nürnberg eröffnet.",
    ],
)
def test_false_or_old_moves(text):
    assert signals(text, CITY, "news", TODAY) == []


def test_manager_names():
    assert executive("Geschäftsführer: Karl Heinz Müller")[0] == "Karl Heinz Müller"
    text = "Geschäftsführung\nUnser Team\nGeschäftsführer: Max Beispiel"
    assert executive(text)[0] == "Max Beispiel"
    assert executive("Geschäftsführer: Max Beispiel Telefon 0911")[0] == "Max Beispiel"


@pytest.mark.django_db
class TestAudit:
    def test_two_vacancies_on_one_page_are_both_recorded(self, sampled):  # noqa: F811
        jobs = "<p>Office Manager (m/w/d) Nürnberg</p><p>Recruiter (m/w/d) Nürnberg</p>"
        audit_sample(sampled(), FakeWeb({**PAGES, HOME + "karriere": jobs}))
        row = Evidence.objects.get(value="office_or_hr_vacancy")
        assert "Office Manager" in row.excerpt
        assert "Recruiter" in row.excerpt

    def test_changed_page_replaces_unverified_rows_only(self, sampled):  # noqa: F811
        run = sampled()
        audit_sample(run, FakeWeb(PAGES))
        Evidence.objects.filter(value="office_or_hr_vacancy").update(confidence="verified")
        about = "<p>Am Standort Nürnberg arbeiten 130 Beschäftigte.</p>"
        changed = {**PAGES, HOME + "ueber-uns": about, HOME + "karriere": "", HOME + "news": ""}
        audit_sample(run, FakeWeb(changed))
        assert Evidence.objects.filter(value="office_or_hr_vacancy").count() == 1  # Verified.
        local = Evidence.objects.filter(field="site_staff", scope="site")
        assert list(local.values_list("value", flat=True)) == ["130"]
        assert audit_of("Alpha GmbH")["fields"]["site_staff"] == "found"
        assert summary(run)["signals_found"] == {
            "office_or_hr_vacancy": 0,  # The page no longer shows it.
            "office_opening_or_move": 0,
        }

    def test_unreachable_page_keeps_earlier_evidence(self, sampled):  # noqa: F811
        run = sampled()
        audit_sample(run, FakeWeb(PAGES))
        before = Evidence.objects.count()
        audit_sample(run, FakeWeb({}))
        assert Evidence.objects.count() == before

    def test_conflicts_reach_the_review_sheet(self, sampled, campaign):  # noqa: F811
        pages = {
            **PAGES,
            HOME + "karriere": "<p>In Nürnberg gibt es eine Kantine.</p>",
            HOME + "news": "<p>In Nürnberg gibt es keine Kantine.</p>",
        }
        run = sampled()
        audit_sample(run, FakeWeb(pages))
        sheet = review_csv(run, run_campaign(campaign, "research")).lstrip("\ufeff")
        rows = {r["company"]: r for r in csv.DictReader(io.StringIO(sheet))}
        assert rows["Alpha GmbH"]["conflicts"] == "canteen"

    def test_longer_house_number_is_another_address(self, sampled):  # noqa: F811
        other = "<p>Fremde GmbH</p><p>Teststraße 12</p><p>Geschäftsführer: Max Beispiel</p>"
        audit_sample(sampled(), FakeWeb({**PAGES, HOME + "impressum": other}))
        assert Contact.objects.count() == 0
        assert audit_of("Alpha GmbH")["fields"]["address"] == "unknown"

    def test_other_office_of_a_seed_company_is_not_a_new_employer(self, research, extract):  # noqa: F811
        path = extract((10, 0.01, office("DATEV")), (11, 0.02, office("Neu GmbH", number="2")))
        run = discover(research, path)
        assert (run.counts["distinct_sites"], run.counts["distinct_employers"]) == (2, 1)
        assert choose_sample(run, size=20, seed=1) == ["osm-n11"]
        assert not Site.objects.filter(site_id="osm-n10").exists()
