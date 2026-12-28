"""Text extraction. E1 to E6 receive the text only; expected values are compared here."""

import datetime as dt

import pytest
from django.conf import settings

from engines.lead_engine.canteen import canteen
from engines.lead_engine.decision_makers import executive
from engines.lead_engine.extract import forbids_automation, links, page_text, site_facts
from engines.lead_engine.headcount import staff_claims
from engines.lead_engine.signals import signals
from tests.conftest import load

CITY = "Nürnberg"
TODAY = dt.date(2026, 12, 27)


@pytest.mark.parametrize("case", load("extraction.json"), ids=lambda c: c["id"])
def test_extraction_cases(case):
    facts = site_facts(case["text"], CITY)
    assert {k: facts[k] for k in case["expected"]} == case["expected"]
    for quote in facts["quotes"]:
        assert quote in case["text"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Am Standort Nürnberg arbeiten rund 1.200 Beschäftigte.", [(1200, "site")]),
        ("In Nürnberg arbeiten 120 Personen.", [(120, "city")]),
        ("Wir sind 80 engagierte Mitarbeiterinnen und Mitarbeiter.", [(80, "group")]),
        ("Weltweit 900 Mitarbeitende, Hauptsitz Nürnberg.", [(900, "group")]),
        ("Im Teilecenter Dortmund arbeiten rund 40 Mitarbeiter.", [(40, "unspecified")]),
        ("Über 40 Standorte, knapp 1.600 Mitarbeiter.", [(1600, "group")]),
        ("1998 mit 20 Mitarbeitern in Nürnberg gegründet.", []),
        ("Seit 2015 in Nürnberg. 30 Jahre Erfahrung.", []),
        ("Wir betreuen 500 Personen als Kunden in Nürnberg.", []),
    ],
)
def test_staff_scope(text, expected):
    assert [(c.value, c.scope) for c in staff_claims(text, CITY)] == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Am Standort Nürnberg gibt es keine Kantine.", "no"),
        ("In München gibt es eine Kantine.", "unknown"),
        ("Wir bieten eine Kantine.", "unknown"),
        ("Unsere Kantine in Nürnberg. Im Büro Nürnberg gibt es keine Kantine.", "conflict"),
        ("Wir beliefern jede Kantine in Nürnberg.", "unknown"),
    ],
)
def test_canteen_needs_this_city(text, expected):
    assert canteen(text, CITY)[0] == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Geschäftsführer: Dr. Max Mustermann\nRegister",
            ("Dr. Max Mustermann", "Geschäftsführer"),
        ),
        ("Vertreten durch\nErika Beispiel", ("Erika Beispiel", "Vertreten durch")),
        ("Vertreten durch: Muster Verwaltungs GmbH", None),
        ("Geschäftsführer: Telefon 0911", None),
        ("Kontakt: Max Mustermann", None),
    ],
)
def test_executive(text, expected):
    assert executive(text) == expected


def found(text, kind="career", city=CITY):
    return signals(text, city, kind, TODAY)


def test_vacancy_positive_negative_and_duplicate():
    line = "Office Manager (m/w/d) in Nürnberg"
    hit = found(line)
    assert [(s.type, s.scope, s.excerpt) for s in hit] == [("office_or_hr_vacancy", "city", line)]
    assert len(found(f"{line}\nText\n{line}")) == 1
    assert found("Softwareentwickler (m/w/d) in Nürnberg") == []
    assert found("Unser Office Manager hilft gern. Nürnberg") == []
    assert found("Office Manager (m/w/d) in Nürnberg für unseren Kunden") == []


def test_vacancy_without_the_city_is_kept_but_not_associated():
    assert [s.scope for s in found("Personalreferent (m/w/d)\nMünchen")] == ["unspecified"]


def test_move_positive_negative_and_duplicate():
    text = "Am 15.10.2026 haben wir unser neues Büro in Nürnberg eröffnet."
    hit = found(text, "news")
    assert [(s.type, s.scope, s.event_date) for s in hit] == [
        ("office_opening_or_move", "city", dt.date(2026, 10, 15))
    ]
    assert len(found(f"{text}\n{text}", "news")) == 1
    assert found("Wir haben ein neues Büro in Hamburg eröffnet.", "news") == []
    assert found("Neues Produkt aus Nürnberg vorgestellt.", "news") == []
    assert found("2009 bezogen wir unser neues Büro in Nürnberg.", "news") == []


def test_move_without_a_date_invents_none():
    hit = found("Wir haben unser neues Büro in Nürnberg eröffnet.", "news")
    assert [s.event_date for s in hit] == [None]


def test_contact_details_are_removed_from_excerpts():
    hit = found("Office Manager (m/w/d) Nürnberg, Bewerbung an a.b@firma.de oder 0911 1234567")
    assert "@" not in hit[0].excerpt
    assert "1234567" not in hit[0].excerpt


def test_terms_that_forbid_automation():
    assert forbids_automation("Das automatisierte Auslesen der Inhalte ist nicht gestattet.")
    assert forbids_automation("Text and Data Mining gemäß § 44b UrhG bleibt vorbehalten.")
    assert not forbids_automation("Diese Website nutzt automatisierte Verfahren.")


def test_html_to_text_and_links():
    page = (
        "<html><script>120 Mitarbeiter</script><p>Hallo&nbsp;<b>Welt</b></p><p>Zwei</p>"
        '<a href="/impressum">Impressum</a><a href="https://other.example/jobs">Jobs</a>'
        '<a href="https://karriere.a.example/">Karriere</a></html>'
    )
    assert page_text(page).splitlines()[:2] == ["Hallo Welt", "Zwei"]
    assert links(page, "https://www.a.example/") == {
        "imprint": "https://www.a.example/impressum",
        "career": "https://karriere.a.example/",
    }


def test_reference_answers_are_not_used_by_application_code():
    for package in ("crm", "outreach", "inbound", "discovery", "engines", "core"):
        for path in (settings.BASE_DIR / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "extraction.json" not in text
            assert 'staff_conflict": True' not in text
