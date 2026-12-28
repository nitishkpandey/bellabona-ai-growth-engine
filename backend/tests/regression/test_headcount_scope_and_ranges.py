"""Wider cases behind the seven independent failures of milestone 2B."""

import csv
import io
from datetime import date

import pytest

from crm.models import Evidence, Site
from discovery.models import Candidate
from engines.lead_engine.canteen import canteen, meal_notes
from engines.lead_engine.enrichment import audit_sample, review_csv, sampled, summary
from engines.lead_engine.headcount import is_minimum, precision, staff_claims, staff_ranges
from engines.lead_engine.signals import past_or_planned, signals
from engines.lead_engine.targets import TargetProblem, import_targets
from engines.lead_engine.verification import run_campaign
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract  # noqa: F401
from tests.integration.test_targets import HOME, PAGES, path, row  # noqa: F401

CITY = "Nürnberg"
TODAY = date(2026, 12, 27)
LONG = "Friedrich-Alexander-Beispielstraße"


def places():
    return {s.address: s.site_id for s in Site.objects.all()}


class TestIdentity:
    def test_repeated_rows_are_counted_apart(self, campaign, path):  # noqa: F811
        run = import_targets(campaign, [row(), row(), row(address="Teststr. 1")], path)
        assert run.counts["by_status"] == {"employer": 1}
        assert run.counts["repeated_rows"] == 2
        assert (Candidate.objects.count(), Site.objects.count()) == (1, 1)

    def test_a_repeated_row_that_contradicts_the_first_is_refused(self, campaign, path):  # noqa: F811
        with pytest.raises(TargetProblem, match="Row 2 repeats row 1 with another website"):
            import_targets(campaign, [row(), row(website="https://other.example/")], path)
        assert Candidate.objects.count() == 0

    def test_colliding_places_keep_their_ids_in_any_order(self, campaign, path):  # noqa: F811
        rows = [row("Beispiel Verwaltungsgesellschaft", f"{LONG} {n}") for n in (10, 12, 14)]
        import_targets(campaign, rows, path)
        first = places()
        for again in (rows[::-1], rows[1:2], rows):
            run = import_targets(campaign, again, path)
            assert places() == first
            assert len(sampled(run)) == len(again)
        assert len(set(first.values())) == 3
        assert max(map(len, first.values())) <= Candidate._meta.get_field("candidate_id").max_length

    def test_an_existing_id_stays_with_its_own_place(self, campaign, path):  # noqa: F811
        import_targets(campaign, [row(address=f"{LONG} 10")], path)
        old = places()
        import_targets(campaign, [row(address=f"{LONG} 12"), row(address=f"{LONG} 10")], path)
        new = places()
        assert (
            new[f"{LONG} 10"] == old[f"{LONG} 10"] == "target-alpha-gmbh-friedrich-alexander-beis"
        )
        assert new[f"{LONG} 12"] != new[f"{LONG} 10"]
        texts = Evidence.objects.filter(site__address=f"{LONG} 10").values_list("value", flat=True)
        assert list(texts) == [f"{LONG} 10"]

    def test_punctuation_in_house_numbers_is_not_lost(self, campaign, path):  # noqa: F811
        import_targets(campaign, [row(address="Testweg 1/2"), row(address="Testweg 12")], path)
        assert Site.objects.count() == 2

    def test_long_company_names_do_not_collide(self, campaign, path):  # noqa: F811
        name = "Beispiel Verwaltungsgesellschaft Nord"
        import_targets(campaign, [row(name), row(name.replace("Nord", "Sued"))], path)
        assert Site.objects.values("company").distinct().count() == 2

    def test_two_spellings_of_one_company_do_not_depend_on_order(self, campaign, path):  # noqa: F811
        rows = [row("ALPHA"), row()]
        import_targets(campaign, rows, path)
        first = places()
        run = import_targets(campaign, rows[::-1], path)
        assert places() == first
        assert run.counts["by_status"] == {"employer": 1, "duplicate": 1}


class TestRanges:
    @pytest.mark.parametrize(
        ("words", "low", "high"),
        [
            ("80 bis 120", 80, 120),
            ("80-120", 80, 120),
            ("80 – 120", 80, 120),
            ("zwischen 80 und 120", 80, 120),
            ("1.000 bis 1.200", 1000, 1200),
            ("bis zu 120", None, 120),
            ("maximal 120", None, 120),
        ],
    )
    def test_a_range_is_never_a_point(self, words, low, high):
        text = f"Am Standort Nürnberg arbeiten {words} Mitarbeitende."
        assert staff_claims(text, CITY, TODAY) == []
        assert [(r.low, r.high, r.scope) for r in staff_ranges(text, CITY, TODAY)] == [
            (low, high, "site")
        ]

    def test_points_lower_bounds_and_dates_survive(self):
        text = "Am Standort Nürnberg arbeiten mehr als 80 Mitarbeitende."
        assert [c.value for c in staff_claims(text, CITY, TODAY)] == [80]
        assert is_minimum(text, 80) and staff_ranges(text, CITY, TODAY) == []
        old = "2019: 80 bis 120 Mitarbeitende am Standort Nürnberg."
        assert staff_ranges(old, CITY, TODAY) == []

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("mehr als 80 Mitarbeitende", "at least"),
            ("80+ Mitarbeitende", "at least"),
            ("rund 80 Mitarbeitende", "about"),
            ("knapp 80 Mitarbeitende", "about"),
            ("circa 80 Mitarbeitende", "about"),
            ("80 Mitarbeitende", "as stated"),
        ],
    )
    def test_precision(self, text, expected):
        assert precision(text, 80) == expected


class TestSignalTiming:
    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            ("Office Manager (m/w/d) Nürnberg\nBewerbungsschluss: 1. April 2026", "expired"),
            (
                "Office Manager (m/w/d) Nürnberg\nBitte bewerben Sie sich bis zum 01.04.26",
                "expired",
            ),
            ("Office Manager (m/w/d) Nürnberg\nBewerbungsfrist abgelaufen", "expired"),
        ],
    )
    def test_closed_vacancies_go_to_the_notes(self, text, reason):
        assert signals(text, CITY, "career", TODAY) == []
        assert [n.reason for n in past_or_planned(text, CITY, "career", TODAY)] == [reason]

    @pytest.mark.parametrize(
        "text",
        [
            "HR Manager (m/w/d) Nürnberg – Bewerbungsfrist 31.01.2027",
            "HR Manager (m/w/d) Nürnberg, Start 01.04.2027",
            "HR Manager (m/w/d) Nürnberg – Bewerbungsfrist 27.12.2026",
            "HR Manager (m/w/d) Nürnberg\nVeröffentlicht am 01.10.2026",
        ],
    )
    def test_open_vacancies_stay(self, text):
        assert [s.scope for s in signals(text, CITY, "career", TODAY)] == ["city"]
        assert past_or_planned(text, CITY, "career", TODAY) == []

    def test_a_deadline_belongs_to_the_job_above_it(self):
        text = (
            "Office Manager (m/w/d) Nürnberg\nBewerbungsfrist 01.04.2023\n"
            "HR Manager (m/w/d) Nürnberg\nVollzeit"
        )
        assert [s.excerpt[:10] for s in signals(text, CITY, "career", TODAY)] == ["HR Manager"]

    def test_the_date_of_reading_decides(self):
        text = "HR Manager (m/w/d) Nürnberg – Bewerbungsfrist 01.04.2023"
        assert len(signals(text, CITY, "career", date(2023, 3, 1))) == 1

    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            ("Am 10.03.2027 eröffnen wir unser neues Büro in Nürnberg.", "planned"),
            ("Im März 2027 eröffnen wir unser neues Büro in Nürnberg.", "planned"),
            ("Unser Umzug in das neue Büro in Nürnberg ist geplant.", "planned"),
            ("Bis 2030 soll in Nürnberg unsere neue Zentrale entstehen.", "planned"),
            ("Wir haben entschieden: In Nürnberg wird ein neues Büro eröffnet.", "planned"),
            ("Der Umzug in das neue Büro in Nürnberg wurde gestoppt.", "cancelled"),
            ("Wir werden nicht in ein neues Büro in Nürnberg ziehen.", "cancelled"),
        ],
    )
    def test_plans_and_cancellations_go_to_the_notes(self, text, reason):
        assert signals(text, CITY, "news", TODAY) == []
        assert [n.reason for n in past_or_planned(text, CITY, "news", TODAY)] == [reason]

    @pytest.mark.parametrize(
        "text",
        [
            "Am 10.12.2026 haben wir unser neues Büro in Nürnberg eröffnet, Mietvertrag bis 2036.",
            "Wir sind im November 2026 in unser neues Büro in Nürnberg umgezogen.",
            "Wir haben unser neues Büro in Nürnberg eröffnet, dort werden Kunden beraten.",
            "Wir haben unser neues Büro in Nürnberg eröffnet, nicht weit vom Bahnhof.",
        ],
    )
    def test_completed_moves_stay(self, text):
        assert [s.scope for s in signals(text, CITY, "news", TODAY)] == ["city"]


def test_scopes_ranges_and_notes_reach_the_results(campaign, path):  # noqa: F811
    run = import_targets(campaign, [row()], path)
    pages = {
        **PAGES,
        HOME + "karriere/nuernberg": "<p>In Nürnberg arbeiten 300 Mitarbeitende.</p>"
        "<p>Am Standort Nürnberg arbeiten 80 bis 120 Mitarbeitende.</p>"
        "<p>HR Manager (m/w/d) Nürnberg – Bewerbungsfrist 01.04.2023</p>",
    }
    audit_sample(run, FakeWeb(pages), extra_pages=5)
    counts = summary(run)
    assert (counts["fields_found"]["site_staff"], counts["city_staff_found"]) == (0, 1)
    assert not any(counts["signals_found"].values())
    text = review_csv(run, run_campaign(campaign, "research"))
    result = next(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    assert result["staff_ranges"].startswith("80-120 (site)")
    assert result["signal_notes"].startswith("expired: HR Manager")
    assert result["site_staff_accepted"] == "unknown"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Im Innendienst waren 840 Mitarbeitende (Vorjahr: 830) beschäftigt, davon 774 in der "
            "Unternehmenszentrale in Nürnberg.",
            [(840, "group"), (774, "city")],
        ),
        (
            "Wir haben 500 Mitarbeitende, davon 80 am Standort Nürnberg.",
            [(500, "group"), (80, "site")],
        ),
        ("In Nürnberg arbeiten 300 Mitarbeitende, davon 20 Auszubildende.", [(300, "city")]),
    ],
)
def test_the_local_share_of_a_total_is_the_local_figure(text, expected):
    assert [(c.value, c.scope) for c in staff_claims(text, CITY, TODAY)] == expected


def test_a_labelled_trainee_place_is_not_a_vacancy():
    text = "Stellenbezeichnung Auszubildende Kaufleute für Büromanagement (m/w/d) Nürnberg"
    assert signals(text, CITY, "career", TODAY) == []
    text = "Stellenbezeichnung Personalreferent (m/w/d) Nürnberg"
    assert len(signals(text, CITY, "career", TODAY)) == 1


def test_other_word_for_a_canteen():
    assert canteen("In Nürnberg haben wir eine eigene Betriebsgastronomie.", CITY)[0] == "yes"
    assert [n.value for n in meal_notes("Betriebsgastronomie mit Außenbereich", CITY)] == [
        "canteen mentioned, site not stated"
    ]
