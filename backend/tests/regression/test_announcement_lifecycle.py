"""Defects confirmed in the independent 2D and 2E review. All employers and people are invented."""

import csv
import json
from datetime import date

import pytest

from crm.signals import MOVE, VACANCY
from discovery.shortlist import FactProblem, join_signals
from engines.lead_engine.signals import judged_signals

from .test_research_shortlist import HEAD, complete, fact, places, rank  # noqa: F401

TODAY, LIMITS = date(2026, 12, 27), {VACANCY: 60, MOVE: 180}


def without(field, facts):
    return [f for f in facts if f["field"] != field]


@pytest.mark.django_db
class TestReadiness:
    @pytest.fixture(autouse=True)
    def place(self, places):  # noqa: F811
        places("a")

    @pytest.fixture
    def assess(self, rank):  # noqa: F811
        return lambda *facts: rank([*facts])[0]["a"]

    @pytest.mark.parametrize(
        "person", ["", "Beispiel", "HR Team", "Unser Personalteam", "Team Nord"]
    )
    def test_a_contact_needs_the_name_of_a_person(self, assess, person):
        facts = without("contact", complete("a"))
        row = assess(*facts, fact("a", "contact", "Office Manager", person=person))
        assert (row["group"], row["person"]) == ("incomplete", "")
        assert "named contact" not in row["reasons"]
        assert "local_contact" not in row["points_by_part"]

    def test_the_named_contact_is_exported_with_its_own_page(self, places, rank):  # noqa: F811
        facts = [
            *without("contact", complete("a")),
            fact("a", "contact", "Office Manager", source_url="https://example.com/anonymous"),
            fact("a", "contact", "Personalleiterin", person="Alexander Beispiel",
                 source_url="https://example.com/people"),
        ]  # fmt: skip
        rows, report, out = rank(facts)
        row = rows["a"]
        assert (row["group"], row["person"], row["role"], row["contact_url"]) == (
            "ready",
            "Alexander Beispiel",
            "Personalleiterin",
            "https://example.com/people",
        )
        assert "Alexander" not in json.dumps(report) + row["reasons"]
        assert (out / "ready.csv").stat().st_mode & 0o077 == 0

    @pytest.mark.parametrize(
        ("rows", "expected"),
        [
            ([("yes", "Erika Beispiel", "site")], "evidence on file"),
            ([("yes", "erika  beispiel", "company")], "evidence on file"),
            ([("no", "Erika Beispiel", "site")], "not supported"),
            ([("yes", "Max Muster", "site")], "not supported"),
            ([("yes", "", "site")], "not supported"),
            ([("yes", "Erika Beispiel", "group")], "not supported"),
            ([("maybe", "Erika Beispiel", "site")], "not supported"),
            ([("yes", "Erika Beispiel", "site"), ("no", "Erika Beispiel", "site")],
             "not supported"),
            ([("yes", "Erika Beispiel", "site"), ("no", "", "site")], "not supported"),
            ([], "none"),
        ],
    )  # fmt: skip
    def test_authority_belongs_to_the_selected_contact(self, rank, rows, expected):  # noqa: F811
        facts = [fact("a", "buyer_authority", v, person=p, scope=s) for v, p, s in rows]
        found, report, _ = rank([*complete("a"), *facts])
        positive = expected == "evidence on file"
        assert found["a"]["buyer_authority"] == expected
        assert ("buyer authority" in found["a"]["missing"]) is not positive
        assert report["buyer_authority_documented"] == positive

    def test_a_company_total_needs_proof_of_a_single_workplace(self, assess):
        facts = [*without("site_staff", complete("a"))]
        total = fact("a", "site_staff", "90", scope="company")
        one = fact("a", "single_workplace", "yes", scope="company")
        row = assess(*facts, total)
        assert (row["group"], row["staff"], row["confidence"]) == ("review", "90", "low")
        assert "single workplace" in row["problems"]
        assert "headcount" not in row["points_by_part"]
        assert assess(*facts, total, one)["group"] == "ready"
        no = fact("a", "single_workplace", "no", scope="company")
        assert assess(*facts, total, no)["group"] == "review"
        assert assess(*facts, total, one, no)["group"] == "review"
        # A total below the minimum still rules the site out. A site figure stands on its own.
        assert assess(*facts, total | {"value": "49"})["group"] == "rejected"
        row = assess(*facts, total, fact("a", "site_staff", "70"))
        assert (row["group"], row["staff"], row["wider_staff"]) == ("ready", "70", "90 (company)")

    @pytest.mark.parametrize(
        ("address", "same"),
        [
            ("Testweg 1, 90411 Nürnberg", True),
            ("Testweg 1 D-90411 Nürnberg", True),
            ("Testweg 1, Nürnberg", True),
            ("TESTWEG 1", True),
            ("Testweg 12, 90411 Nürnberg", False),
            ("Testweg 1a, 90411 Nürnberg", False),
            ("Testweg 1 a", False),
            ("Testweg 1/2", False),
            ("Testweg 1-3", False),
            ("Alter Testweg 1", False),
            ("90411 Nürnberg", False),
        ],
    )
    def test_the_sourced_address_is_this_address(self, assess, address, same):
        row = assess(*without("address", complete("a")), fact("a", "address", address))
        assert row["group"] == ("ready" if same else "incomplete")
        assert ("address differs" in row["facts_not_used"]) is not same

    def test_street_spellings_match(self, places, rank):  # noqa: F811
        places("b", address="Prüfstr. 5–7", city="X")
        facts = [
            *without("address", complete("b")),
            fact("b", "address", "Prüfstraße 5-7, 90411 X"),
        ]
        assert rank(facts)[0]["b"]["group"] == "ready"

    @pytest.mark.parametrize("field", ["site_staff", "address", "contact"])
    def test_a_fact_checked_after_today_is_not_used(self, assess, field):
        facts = [f | {"checked_on": "2026-12-28"} if f["field"] == field else f
                 for f in complete("a")]  # fmt: skip
        row = assess(*facts)
        assert row["group"] == "incomplete"
        assert f"{field} checked on 2026-12-28" in row["facts_not_used"]


class TestDates:
    """Read on 27 December 2026. 180 days earlier is 30 June."""

    def judge(self, prefix, published=date(2026, 12, 15)):
        text = f"{prefix} haben wir unser neues Büro in Nürnberg eröffnet."
        (found,) = judged_signals(text, "Nürnberg", "news", TODAY, LIMITS, published)
        return found.reason, found.event_date

    @pytest.mark.parametrize(
        ("prefix", "reason", "event"),
        [
            ("Im Januar", "old", None),
            ("Im Mai", "old", None),
            ("Im Juni", "", None),  # Its last day is 30 June.
            ("Im November", "", None),
            ("Im Dezember", "", None),
            ("Am 31. Februar", "undated", None),
            ("Am 31. November 2026", "undated", None),
            ("Am 31.11.2026", "undated", None),
            ("Am 31.11.", "undated", None),
            ("Am 3.1.", "old", date(2026, 1, 3)),
            ("Am 3.12.", "", date(2026, 12, 3)),
            ("Am 2. Dezember", "", date(2026, 12, 2)),
            ("Anfang des Jahres", "undated", None),
            ("Im vergangenen Jahr", "undated", None),
            ("Im Frühjahr", "undated", None),
        ],
    )
    def test_words_in_a_december_article(self, prefix, reason, event):
        assert self.judge(prefix) == (reason, event)

    def test_a_month_can_belong_to_the_year_before(self):
        text = "Im Dezember haben wir unser neues Büro in Nürnberg eröffnet."
        read, article = date(2027, 1, 20), date(2027, 1, 10)
        (found,) = judged_signals(text, "Nürnberg", "news", read, LIMITS, article)
        assert (found.reason, found.reported_on) == ("", article)


def finding(**values):
    return {
        "employer_id": "a",
        "url": "https://example.com/news",
        "source_type": "press",
        "method": "automatic",
        "field": "signal",
        "value": MOVE,
        "scope": "city",
        "event_date": "",
        "reported_on": "2026-11-20",
        "quote": "Wir haben unser neues Büro in Nürnberg bezogen.",
        "checked_on": "2026-12-27",
        **values,
    }


JOB = {"value": VACANCY, "source_type": "career", "reported_on": ""}


class TestJoin:
    def join(self, *findings, facts=(), known=("a",)):
        return join_signals(list(facts), list(findings), set(known), LIMITS, TODAY)

    def test_a_new_employer_is_joined_by_its_identifier(self):
        ((row,), left_out) = self.join(finding(employer_id="brand-new"), known=["brand-new"])
        assert left_out == []
        assert (row["site_id"], row["field"], row["value"]) == ("brand-new", "signal", MOVE)
        assert (row["event_date"], row["reported_on"]) == ("", "2026-11-20")
        assert (row["method"], row["person"]) == ("automatic", "")

    @pytest.mark.parametrize(
        ("change", "reason"),
        [
            ({"scope": "group"}, "scope"),
            ({"scope": "unspecified"}, "scope"),
            ({"reported_on": "2026-06-29"}, "old"),
            ({"reported_on": ""}, "undated"),
            ({"event_date": "2026-01-03"}, "old"),
            ({"checked_on": "2026-12-28"}, "future"),
            ({"value": "rumour"}, "not tracked"),
            ({"url": "file:///etc/hosts"}, "source"),
            ({"quote": ""}, "source"),
            (JOB | {"source_type": "third_party"}, "source"),
            (JOB | {"event_date": "2026-10-27"}, "old"),
        ],
    )
    def test_rules(self, change, reason):
        facts, (left,) = self.join(finding(**change))
        assert facts == [] and reason in left

    def test_other_fields_are_not_signals(self):
        assert self.join(finding(field="staff", value="80")) == ([], [])

    def test_an_unknown_employer_stops_the_join(self):
        with pytest.raises(FactProblem, match="unknown"):
            self.join(finding(employer_id="nobody"))

    def test_a_staffing_firms_adverts_do_not_count(self):
        judged = finding(**JOB | {"field": "not_current", "value": f"{VACANCY}: staffing firm"})
        old = [
            fact("a", "signal", VACANCY),
            fact("a", "signal", MOVE),
            fact("b", "signal", VACANCY),
        ]
        facts, left = self.join(judged, finding(**JOB), facts=old, known=["a", "b"])
        assert [(f["site_id"], f["value"]) for f in facts] == [("a", MOVE), ("b", VACANCY)]
        assert len(left) == 2 and all("staffing firm" in reason for reason in left)

    def test_automatic_evidence_replaces_only_the_same_manual_signal(self):
        old = [fact("a", "signal", MOVE), fact("a", "signal", VACANCY), fact("a", "contact", "HR")]
        facts, _ = self.join(finding(), facts=old)
        assert sorted((f["field"], f["value"], f["method"]) for f in facts) == [
            ("contact", "HR", "manual"),
            ("signal", MOVE, "automatic"),
            ("signal", VACANCY, "manual"),
        ]
        assert self.join(finding(), facts=facts)[0] == facts  # A second join changes nothing.


@pytest.mark.django_db
def test_an_announcement_stays_an_announcement_until_the_export(places, rank):  # noqa: F811
    for name in ("a", "b"):
        places(name)
    dated = finding(employer_id="b", event_date="2026-11-18")
    facts, _ = join_signals(
        [*complete("a"), *complete("b")], [finding(), dated], {"a", "b"}, LIMITS, TODAY
    )
    rows, report, out = rank(facts)
    a, b = rows["a"], rows["b"]
    assert (a["signals"], a["announcements"]) == ("", f"{MOVE}, reported on 2026-11-20")
    assert "current signal" in a["missing"] and "current_signal" not in a["points_by_part"]
    assert "day of the move unknown" in a["reasons"]
    assert (b["signals"], b["announcements"]) == (MOVE, "")
    assert f"current signal: {MOVE}, 2026-11-18" in b["reasons"]
    assert report["current_signals_automatic"] == {MOVE: 1}
    assert report["announcements_automatic"] == {MOVE: 1}
    with (out / "ready.csv").open(encoding="utf-8-sig", newline="") as handle:
        assert {r["site_id"]: r["announcements"] for r in csv.DictReader(handle)} == {
            "a": f"{MOVE}, reported on 2026-11-20",
            "b": "",
        }


@pytest.mark.django_db
def test_an_old_announcement_is_not_shown_as_current(places, rank):  # noqa: F811
    places("a")
    old = fact("a", "signal", MOVE, reported_on="2026-06-29")
    row = rank([*complete("a"), old])[0]["a"]
    assert (row["announcements"], row["signals_not_current"]) == ("", f"{MOVE} (old)")


def test_address_in_another_town_does_not_confirm_site(places, rank):  # noqa: F811
    places("different", city="Fürth")
    facts = [
        *without("address", complete("different")),
        fact("different", "address", "Testweg 1, 91052 Erlangen"),
    ]
    assert rank(facts)[0]["different"]["group"] == "incomplete"


def test_invalid_zero_month_cannot_be_dated_by_article():
    text = "Am 12.00. haben wir unser neues Büro in Nürnberg eröffnet."
    [move] = judged_signals(text, "Nürnberg", "news", TODAY, LIMITS, date(2026, 12, 15))
    assert move.reason and move.event_date is None
