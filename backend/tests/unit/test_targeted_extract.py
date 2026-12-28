"""Text rules added for the targeted pilot. All companies and people are invented."""

import datetime as dt

import pytest

from crm.coverage import same_place
from engines.lead_engine.canteen import canteen, meal_notes
from engines.lead_engine.decision_makers import bare_role, staff_contact, staff_contacts
from engines.lead_engine.extract import deep_links
from engines.lead_engine.headcount import is_minimum, staff_claims, staff_ranges
from engines.lead_engine.signals import signals

CITY = "Nürnberg"
TODAY = dt.date(2026, 12, 27)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("At our Nuremberg office we have 180 employees.", [(180, "site")]),
        ("We have 1,200 employees worldwide.", [(1200, "group")]),
        ("Headquartered in Nuremberg, the company has 400 employees.", [(400, "group")]),
        ("In Nürnberg, München und Berlin arbeiten 300 Mitarbeitende.", [(300, "group")]),
        ("Mehr als 100 Mitarbeitende arbeiten in unserem Nürnberger Büro.", [(100, "site")]),
        ("500+ Mitarbeitende in Nürnberg", [(500, "city")]),
        ("Über 5.000 Kunden in Nürnberg vertrauen uns.", []),
        ("Unser Umsatz in Nürnberg beträgt 80 Millionen Euro.", []),
        ("Unser Team in Nürnberg wächst kontinuierlich.", []),
    ],
)
def test_staff_scope(text, expected):
    assert [(c.value, c.scope) for c in staff_claims(text, CITY)] == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Mehr als 100 Mitarbeitende arbeiten im Nürnberger Büro.", True),
        ("Über 1.100 Mitarbeitende in Nürnberg", True),
        ("100+ Mitarbeitende in Nürnberg", True),
        ("100 Mitarbeitende in Nürnberg", False),
        ("Mehr als 20 Jahre, 100 Mitarbeitende", False),
    ],
)
def test_lower_bounds_are_recognised(text, expected):
    assert is_minimum(text, 1100 if "1.100" in text else 100) is expected


def test_former_canteen_is_not_current():
    assert canteen("Früher hatten wir in Nürnberg eine eigene Kantine.", CITY)[0] == "unknown"
    assert canteen("In Nürnberg haben wir ein Firmenrestaurant.", CITY)[0] == "yes"


def test_meal_notes_never_claim_a_canteen_at_the_site():
    text = (
        "Wir bezuschussen das Mittagessen.\nUnser Betriebsrestaurant kocht täglich frisch.\n"
        "Essenszuschuss in Nürnberg\nEssenszuschuss für unsere Kunden"
    )
    assert [(n.value, n.scope) for n in meal_notes(text, CITY)] == [
        ("meal subsidy", "unspecified"),
        ("canteen mentioned, site not stated", "unspecified"),
        ("meal subsidy", "city"),
    ]
    assert canteen(text, CITY)[0] == "unknown"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Workplace Manager (m/w/d)\nNürnberg", ["city"]),
        ("Personalentwickler (all genders) Nuremberg", ["city"]),
        ("SAP HR Berater (m/w/d) Nürnberg", []),
        ("HR Software Developer (f/m/d) Nuremberg", []),
        ("Office Manager (m/w/d) Nürnberg\nDiese Stelle ist bereits besetzt", []),
        ("Karriere bei uns in Nürnberg", []),
    ],
)
def test_vacancies(text, expected):
    assert [s.scope for s in signals(text, CITY, "career", TODAY)] == expected


def test_only_office_and_hr_people_are_kept():
    page = "Ihre Ansprechpartnerin\nErika Beispiel\nLeiterin Personal\nMax Muster\nVertrieb"
    assert staff_contact(page) == ("Erika Beispiel", "Leiterin Personal")
    assert staff_contact("Erika Beispiel, HR Manager") == ("Erika Beispiel", "HR Manager")
    assert staff_contact("Max Muster\nVertrieb") is None
    assert staff_contact("Unsere Karriere\nHR Manager (m/w/d)") is None


def test_deep_links_prefer_the_city_and_stay_on_the_domain():
    page = (
        '<a href="/karriere/berlin">Standort Berlin</a>'
        '<a href="/karriere/nuernberg">Standort Nürnberg</a>'
        '<a href="/karriere/benefits">Benefits</a>'
        '<a href="/bericht.pdf">Standort Nürnberg</a>'
        '<a href="https://other.example/nuernberg">Nürnberg</a>'
        '<a href="/produkte">Produkte</a><a href="/presse">Presse</a>'
        '<a href="/jobs/office-manager">Office Manager (m/w/d) Nürnberg</a>'
    )
    home = "https://a.example"
    ranked = [(kind, url) for _, kind, url in deep_links(page, home + "/", CITY, "career")]
    assert ranked == [
        ("career", home + "/jobs/office-manager"),
        ("career", home + "/karriere/nuernberg"),
        ("career", home + "/karriere/benefits"),
        ("news", home + "/presse"),
    ]


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        ("Munich", "München", True),
        ("Frankfurt", "Frankfurt am Main", True),
        ("Frankfurt (Oder)", "Frankfurt am Main", False),
        ("Fürth", "Nürnberg", False),
    ],
)
def test_a_city_has_one_identity_under_all_its_names(left, right, same):
    assert same_place(left, right) is same


@pytest.mark.parametrize("city", ["Frankfurt am Main", "Frankfurt"])
def test_the_long_and_the_short_name_are_read_alike(city):
    text = "Am Standort Frankfurt arbeiten 80 Beschäftigte."
    assert [(c.value, c.scope) for c in staff_claims(text, city)] == [(80, "site")]


def test_a_year_before_a_headcount_is_not_a_range():
    text = "2025 – 120 Mitarbeitende in Nürnberg"
    assert staff_ranges(text, "Nürnberg") == staff_claims(text, "Nürnberg") == []
    share = "Wir haben 900 Mitarbeitende, davon 300 – 120 in Nürnberg."
    assert staff_ranges(share, "Nürnberg") == []


@pytest.mark.parametrize(
    "role",
    ["Geschäftsführerin", "Finanzleiter", "CFO", "Leiter Einkauf", "Strategische Einkäuferin"],
)
def test_roles_of_every_persona_can_be_found(role):
    assert staff_contacts(f"Erika Beispiel\n{role}") == [("Erika Beispiel", role)]
    assert bare_role(role) == role
