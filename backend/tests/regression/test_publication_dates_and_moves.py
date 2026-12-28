"""Milestone 2E: an article's own publication date, completed moves and staffing agencies.

Texts are invented. TODAY is 27 December 2026, so a move counts from 30 June 2026.
"""

from datetime import date

import pytest

from crm.signals import signal_age_limits
from discovery.extract import is_staffing_firm, published_on
from discovery.sources import check_sources
from engines.lead_engine.signals import judged_signals
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract  # noqa: F401
from tests.integration.test_sources import run, source  # noqa: F401
from tests.integration.test_targets import HOME, path  # noqa: F401

CITY, TODAY, LIMITS = "Nürnberg", date(2026, 12, 27), signal_age_limits({})
NOVEMBER = date(2026, 11, 17)
MOVED = "Die Beispiel GmbH hat ihren neuen Firmensitz in der Musterstraße 1 in Nürnberg bezogen."


def meta(day, name="article:published_time"):
    return f'<meta property="{name}" content="{day}T10:00:00+00:00" />'


class TestPublishedOn:
    @pytest.mark.parametrize(
        ("html", "expected"),
        [
            (meta("2026-11-17"), NOVEMBER),
            ('<meta content="2026-11-17" property="article:published_time">', NOVEMBER),
            (
                '<script type="application/ld+json">{"datePublished":"2026-11-17T1:0"}</script>',
                NOVEMBER,
            ),
            (
                meta("2026-11-17") + '{"datePublished": "2020-01-01"}',
                NOVEMBER,
            ),  # The article first.
            ('{"datePublished":"2026-11-17"} {"datePublished":"2026-10-01"}', None),  # A list.
            (meta("2026-11-17", "article:modified_time"), None),  # An edit is not news.
            ('{"dateModified":"2026-11-17"}', None),
            (meta("2026-13-45"), None),
            ("<p>17. November 2026</p>", None),
            ("", None),
        ],
    )
    def test_only_one_clear_machine_readable_date_counts(self, html, expected):
        assert published_on(html) == expected


class TestCompletedMoves:
    def judge(self, text, published=NOVEMBER, kind="news"):
        return judged_signals(text, CITY, kind, TODAY, LIMITS, published)

    @pytest.mark.parametrize(
        "text",
        [
            MOVED,
            "In diesem Jahr sind wir in unser neues Büro in Nürnberg umgezogen.",
            "Die Beispiel GmbH hat ihren Firmensitz nach Nürnberg verlegt.",
            "Wir haben 2026 unsere neuen Räumlichkeiten in Nürnberg bezogen.",
        ],
    )
    def test_a_completed_move_without_a_day_uses_the_article_date(self, text):
        (found,) = self.judge(text)
        assert (found.reason, found.event_date, found.reported_on) == ("", None, NOVEMBER)

    @pytest.mark.parametrize(
        ("text", "event"),
        [
            ("Mit der Eröffnung der neuen Produktion am 10. September hat die Beispiel AG beim "
             "Wechsel ihres Firmensitzes nach Nürnberg viel geschafft.", date(2026, 9, 10)),
            ("Am 3. August haben wir unser neues Büro in Nürnberg eröffnet.", date(2026, 8, 3)),
            # A day later in the year than the article belongs to the year before.
            ("Am 3. Dezember haben wir unser neues Büro in Nürnberg eröffnet.", date(2025, 12, 3)),
        ],
    )  # fmt: skip
    def test_a_day_without_a_year_is_the_event_and_not_the_article_date(self, text, event):
        (found,) = self.judge(text)
        assert (found.event_date, found.reported_on) == (event, NOVEMBER)
        assert found.reason == ("old" if event.year == 2025 else "")

    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            ("Ende des Jahres ziehen wir in unser neues Büro in Nürnberg um.", "undated"),
            ("Wir werden unser neues Büro in Nürnberg bald eröffnen.", "planned"),
            ("Der Umzug nach Nürnberg wurde abgesagt.", "cancelled"),
            ("Vor zehn Jahren haben wir unser neues Büro in Nürnberg bezogen.", "undated"),
            ("Damals haben wir unser neues Büro in Nürnberg bezogen.", "undated"),
            ("Seit 1998 haben wir viel erlebt und unser neues Büro in Nürnberg bezogen.", None),
            # Even 31 December 2025 is more than 180 days ago.
            ("2025 haben wir unser neues Büro in Nürnberg bezogen.", "old"),
            ("Am 1. Juli 2025 haben wir unser neues Büro in Nürnberg bezogen.", "old"),
            ("Im Juni 2025 haben wir unser neues Büro in Nürnberg bezogen.", "old"),
            ("2025\nWir haben unser neues Büro in Nürnberg bezogen.", "old"),
            ("Mit der Eröffnung der Filiale wird der Umzug nach Nürnberg vorbereitet.", "planned"),
        ],
    )
    def test_the_article_date_never_makes_these_current(self, text, reason):
        assert [s.reason for s in self.judge(text)] == ([] if reason is None else [reason])
        assert not any(s.reported_on for s in self.judge(text) if not s.reason)

    def test_an_old_or_future_article_and_a_missing_date(self):
        assert [s.reason for s in self.judge(MOVED, date(2026, 6, 30))] == [""]
        assert [s.reason for s in self.judge(MOVED, date(2026, 6, 29))] == ["old"]
        assert [s.reason for s in self.judge(MOVED, date(2026, 12, 28))] == ["undated"]
        assert [s.reason for s in self.judge(MOVED, None)] == ["undated"]

    def test_a_move_to_another_city_is_not_found(self):
        assert self.judge("Wir haben unser neues Büro in Hamburg bezogen.") == []


class TestStaffingFirms:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Unser Betrieb ist spezialisiert auf Arbeitnehmerüberlassung.", True),
            ("Wir sind Ihr Partner für Zeitarbeit und Personalvermittlung.", True),
            ("Wir arbeiten nicht mit Personalvermittlungen zusammen.", False),
            ("Bitte keine Anfragen von Personalvermittlung oder Zeitarbeit an unser Team.", False),
            ("Wir beraten im Arbeitsrecht, zum Beispiel zur Arbeitnehmerüberlassung.", False),
            ("Unser Personalreferent freut sich auf Sie.", False),
        ],
    )  # fmt: skip
    def test_only_the_firms_own_business_counts(self, text, expected):
        assert is_staffing_firm(text) is expected


JOBS = "<p>Personalreferent (m/w/d)</p><p>Einsatzort: Nürnberg</p>"
AGENCY = "<p>Wir sind spezialisiert auf Arbeitnehmerüberlassung.</p>"


@pytest.mark.django_db
class TestCheckSources:
    def check(self, run, tmp_path, pages, kinds):  # noqa: F811
        rows = [source(run, url, source_type=kind) for url, kind in kinds]
        return check_sources(rows, FakeWeb(pages), tmp_path)[1]

    def test_a_staffing_firms_adverts_are_not_a_signal(self, run, tmp_path):  # noqa: F811
        jobs, kinds = HOME + "jobs", [(HOME, "about"), (HOME + "jobs", "career")]
        found = self.check(run, tmp_path, {HOME: AGENCY, jobs: JOBS}, kinds)
        assert [f["value"] for f in found if "office_or_hr" in f["value"]] == [
            "office_or_hr_vacancy: staffing firm"
        ]
        found = self.check(run, tmp_path, {HOME: "<p>Hallo</p>", jobs: JOBS}, kinds)
        assert [f["field"] for f in found] == ["signal"]

    @pytest.mark.parametrize(("kind", "current"), [("press", True), ("career", False)])
    def test_only_an_article_lends_its_date(self, run, tmp_path, kind, current):  # noqa: F811
        day = TODAY.isoformat()  # The fake pages were read on this day.
        page = f"<head>{meta(day)}</head><p>{MOVED}</p>"
        (found,) = self.check(run, tmp_path, {HOME + "a": page}, [(HOME + "a", kind)])
        assert (found["field"] == "signal") is current
        assert found["event_date"] == "" and found["reported_on"] == (day if current else "")
