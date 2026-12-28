"""The workplace of a vacancy, when it stands further down in the advert. Invented examples."""

from datetime import date

import pytest

from engines.lead_engine.signals import past_or_planned, signals

CITY = "Nürnberg"
TODAY = date(2026, 12, 27)
BODY = "\nIhre Aufgaben\nPersonalplanung\nIhr Profil\n"


def scopes(text, city=CITY):
    return [s.scope for s in signals(text, city, "career", TODAY)]


@pytest.mark.parametrize(
    "place",
    [
        "Arbeitsort: Nürnberg",
        "Einsatzort: 90402 Nürnberg",
        "Dienstort – Nürnberg",
        "Work location: Nuremberg",
        "Vollzeit | Standort: Nürnberg | ab sofort",
        "Arbeitsort: 90402 Nürnberg Beginn: sofort",
        "Arbeitsort\nNürnberg",
        "Die Stelle ist zum 01.03.2027 am Standort Nürnberg zu besetzen.",
    ],
)
def test_a_labelled_workplace_gives_the_city(place):
    assert scopes(f"HR Manager (m/w/d){BODY}{place}") == ["city"]


@pytest.mark.parametrize(
    "place",
    [
        "Arbeitsort: Berlin",
        "Arbeitsort: Lauf an der Pegnitz",
        "Arbeitsort: Schwabach bei Nürnberg",
        "Arbeitsort: Nürnberger Straße 5, Fürth",
        "Arbeitsort: Berlin | Firmensitz: Nürnberg",
        "Arbeitsort: Berlin, Firmensitz: Nürnberg",
        "Arbeitsort: Homeoffice",
        "Arbeitsort: Großraum Nürnberg",
        "Arbeitsort: Metropolregion Nürnberg",
        "Im Auftrag unseres Kunden\nArbeitsort: Nürnberg",
    ],
)
def test_another_workplace_does_not(place):
    assert scopes(f"Recruiter (w/m/d){BODY}{place}") == ["unspecified"]


def test_the_rule_works_for_another_city():
    text = f"Teamassistenz und Empfangskraft (m/w/d){BODY}Arbeitsort: Leipzig"
    assert (scopes(text, "Leipzig"), scopes(text)) == (["city"], ["unspecified"])


@pytest.mark.parametrize(
    "footer",
    [
        "Beispiel AG, Musterweg 3, 90402 Nürnberg",
        "Impressum\nStandort: Nürnberg",
        "Kontakt\nBeispiel AG\nStandort: Nürnberg",
        "Sitz der Gesellschaft: Nürnberg",
        "© 2026 Beispiel AG\nStandort: Nürnberg",
    ],
)
def test_a_footer_is_not_a_workplace(footer):
    assert scopes(f"Office Managerin (m/w/d){BODY}{footer}") == ["unspecified"]
    assert scopes(f"Office Managerin (m/w/d){BODY}Arbeitsort: Hamburg\n{footer}") == ["unspecified"]


def test_a_footer_right_below_the_title_is_not_a_workplace():
    assert scopes("Office Managerin (m/w/d)\nImpressum\nBeispiel AG, 90402 Nürnberg") == [
        "unspecified"
    ]


def test_a_labelled_workplace_beats_a_company_address_near_the_title():
    text = f"Office Managerin (m/w/d)\nBeispiel AG, Nürnberg{BODY}Arbeitsort: Dresden"
    assert scopes(text) == ["unspecified"]


def test_the_title_keeps_its_city_unless_the_label_contradicts():
    title = "Personalreferent (m/w/d) Nürnberg"
    assert scopes(f"{title}{BODY}Arbeitsort: hybrid") == ["city"]
    assert scopes(f"{title}{BODY}Arbeitsort: Hamburg") == ["unspecified"]


class TestSeveralAdverts:
    def test_each_advert_has_its_own_workplace(self):
        text = (
            f"HR Manager (m/w/d){BODY}Arbeitsort: Berlin\n"
            f"Recruiter (m/w/d){BODY}Arbeitsort: Nürnberg\n"
            f"Office Manager (m/w/d){BODY}Arbeitsort: Köln"
        )
        assert scopes(text) == ["unspecified", "city", "unspecified"]

    def test_the_next_adverts_workplace_is_not_borrowed(self):
        text = f"HR Manager (m/w/d){BODY}Koch (m/w/d){BODY}Arbeitsort: Nürnberg"
        assert scopes(text) == ["unspecified"]

    def test_the_label_of_the_advert_above_is_not_borrowed(self):
        text = f"HR Manager (m/w/d){BODY}Arbeitsort: Nürnberg\nRecruiter (m/w/d){BODY}Bewerben"
        assert scopes(text) == ["city", "unspecified"]

    @pytest.mark.parametrize("places", [("Berlin", "Nürnberg"), ("Nürnberg", "Berlin")])
    def test_the_same_title_in_two_cities(self, places):
        text = "\n".join(f"HR Manager (m/w/d){BODY}Arbeitsort: {place}" for place in places)
        assert sorted(scopes(text)) == ["city", "unspecified"]

    def test_labels_above_the_titles(self):
        text = (
            f"Arbeitsort: Berlin\nHR Manager (m/w/d){BODY}"
            f"Arbeitsort: Nürnberg\nRecruiter (m/w/d){BODY}Jetzt bewerben"
        )
        found = {s.excerpt[:9]: s.scope for s in signals(text, CITY, "career", TODAY)}
        assert found == {"HR Manage": "unspecified", "Recruiter": "city"}


class TestStaleAdverts:
    @pytest.mark.parametrize("other", ["", f"\nKoch (m/w/d){BODY}Arbeitsort: Nürnberg"])
    def test_an_expired_deadline_further_down_counts(self, other):
        text = f"HR Manager (m/w/d){BODY}Arbeitsort: Nürnberg\nBewerbungsfrist: 01.04.2026{other}"
        assert signals(text, CITY, "career", TODAY) == []
        notes = past_or_planned(text, CITY, "career", TODAY)
        assert [(n.reason, n.scope) for n in notes] == [("expired", "city")]

    @pytest.mark.parametrize("other", ["", f"\nKoch (m/w/d){BODY}Arbeitsort: Nürnberg"])
    def test_a_filled_job_further_down_counts(self, other):
        text = f"HR Manager (m/w/d){BODY}Arbeitsort: Nürnberg\nDie Stelle ist bereits besetzt."
        assert signals(text + other, CITY, "career", TODAY) == []

    def test_the_deadline_of_the_next_advert_is_not_borrowed(self):
        text = (
            f"HR Manager (m/w/d){BODY}Arbeitsort: Nürnberg\n"
            f"Koch (m/w/d){BODY}Bewerbungsfrist: 01.04.2026"
        )
        assert scopes(text) == ["city"]

    def test_a_title_repeated_at_the_end_does_not_hide_the_deadline(self):
        title = "HR Manager (m/w/d)"
        text = f"{title}{BODY}Arbeitsort: Nürnberg\n{title}\nBewerbungsfrist: 01.04.2026"
        assert signals(text, CITY, "career", TODAY) == []


def test_a_long_page_is_read_quickly():
    import time

    text = "HR Manager (m/w/d)\nArbeitsort: Nürnberg\nAufgaben\n" * 500
    start = time.perf_counter()
    signals(text, CITY, "career", TODAY)
    assert time.perf_counter() - start < 5
