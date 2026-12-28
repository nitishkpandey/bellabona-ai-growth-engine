"""Mistakes seen when the live targeted pilot was read by hand. Names are invented here."""

import datetime as dt

import pytest

from engines.lead_engine.decision_makers import staff_contact
from engines.lead_engine.extract import deep_links
from engines.lead_engine.headcount import staff_claims
from engines.lead_engine.signals import signals

CITY = "Nürnberg"
TODAY = dt.date(2026, 12, 27)


@pytest.mark.parametrize(
    "text",
    [
        "Home Industries Services\nPeople & culture About Jobs News Kontakt",
        "Download Alpha\nPersonal Local Starter Kit",
        "Alpha Beispiel\nPersonal",
    ],
)
def test_menu_text_is_not_a_person(text):
    assert staff_contact(text) is None


@pytest.mark.parametrize(
    "role",
    ["Senior HR Manager", "Personalreferentin", "Head of People & Culture", "Office Manager"],
)
def test_real_roles_are_still_found(role):
    assert staff_contact(f"Erika Beispiel\n{role}") == ("Erika Beispiel", role)


def test_old_or_survey_headcounts_are_not_current():
    old = "Bis 2019 wächst Alpha auf 250 Mitarbeitende und bezieht ein großes Büro in Nürnberg."
    assert staff_claims(old, CITY, TODAY) == []
    survey = "Zweiter Platz in der Größenklasse ab 501 Mitarbeitenden."
    assert staff_claims(survey, CITY, TODAY) == []
    since = "Seit 1999 in Nürnberg: heute 80 Mitarbeitende."
    assert [c.value for c in staff_claims(since, CITY, TODAY)] == [80]
    assert [c.value for c in staff_claims("2026: 80 Mitarbeitende", CITY, TODAY)] == [80]


def test_other_languages_and_sales_pages_are_not_followed():
    page = (
        '<a href="/fr/about-us">Nürnberg</a><a href="/es/jobs">Jobs</a>'
        '<a href="/referenzen/nuernberg">Kunde Nürnberg</a><a href="/blog/nuernberg">Nürnberg</a>'
        '<a href="/de/karriere">Karriere</a>'
    )
    urls = [url for *_, url in deep_links(page, "https://a.example/", CITY, "home")]
    assert urls == ["https://a.example/de/karriere"]


def test_history_before_1900_is_not_current():
    text = "Im Jahr 1847 waren in 21 Fabriken 479 Beschäftigte in Nürnberg registriert."
    assert staff_claims(text, CITY, TODAY) == []
    assert [c.value for c in staff_claims("1.847 Beschäftigte in Nürnberg", CITY, TODAY)] == [1847]


@pytest.mark.parametrize(
    "title",
    [
        "Ausbildung zum Kaufmann für Büromanagement (m/w/d) Nürnberg",
        "Praktikum HR (m/w/d) Nürnberg",
        "Werkstudent Human Resources (m/w/d) Nürnberg",
    ],
)
def test_trainee_jobs_are_not_a_buying_signal(title):
    assert signals(title, CITY, "career", TODAY) == []


@pytest.mark.parametrize(
    "title",
    [
        "Personalreferent Ausbildung (m/w/d) Nürnberg",
        "HR Manager Ausbildung & Recruiting (m/w/d) Nürnberg",
    ],
)
def test_hr_jobs_about_training_still_count(title):
    assert [s.type for s in signals(title, CITY, "career", TODAY)] == ["office_or_hr_vacancy"]
