"""Defects confirmed in the 2C review: the regional download, and old signals shown as current."""

import hashlib
import io
import json
from contextlib import nullcontext
from datetime import date, timedelta
from types import SimpleNamespace

import osmium
import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from crm.models import Evidence
from engines.lead_engine.signals import judged_signals, signal_age_limits, signals, why_not_fresh
from engines.lead_engine.verification import run_campaign
from integrations.search import openstreetmap as osm

VACANCY, MOVE = "office_or_hr_vacancy", "office_opening_or_move"
CITY, TODAY = "Nürnberg", date(2026, 12, 27)
LIMITS = {VACANCY: 60, MOVE: 180}
PAGE = "https://download.geofabrik.de/europe/germany/testland.html"


@pytest.fixture
def provider(tmp_path, monkeypatch):
    """A fake provider that serves a real, tiny PBF file."""
    source = tmp_path / "made" / "tiny.osm.pbf"
    source.parent.mkdir()
    header = osmium.io.Header()
    header.set("osmosis_replication_timestamp", "2026-12-26T21:20:00Z")
    with osmium.SimpleWriter(str(source), header=header) as writer:
        tags = {"office": "company", "name": "Beispiel GmbH"}
        writer.add_node(osmium.osm.mutable.Node(id=7, location=(11.07, 49.45), tags=tags))
    data = source.read_bytes()
    state = SimpleNamespace(
        calls=[], data=data, md5=hashlib.md5(data, usedforsecurity=False).hexdigest()
    )

    class Server:
        def __init__(self, url):
            pass

        def set_request_parameter(self, name, value):
            pass

        def make_request(self, url):
            return url

        def open_url(self, url):
            state.calls.append(url)
            reply = SimpleNamespace(
                raise_for_status=lambda: None,
                url=url.replace("latest", "261226"),
                headers={},
                raw=io.BytesIO(state.data),
                text=f"{state.md5}  file",
            )
            return nullcontext(reply)

    monkeypatch.setattr(osm, "ReplicationServer", Server)
    return state


class TestDownload:
    def test_a_fresh_region_is_downloaded_read_and_recorded(self, provider, tmp_path):
        folder = tmp_path / "sources"
        path = osm.fetch_extract(PAGE, folder)
        assert [(p.ref, p.tags["name"]) for p in osm.read_places(path)] == [("n7", "Beispiel GmbH")]
        source = osm.read_source(path)
        assert source["data_date"] == "2026-12-26T21:20:00Z"
        assert source["attribution"] == "© OpenStreetMap contributors"
        names = {"testland.osm.pbf", "testland.osm.pbf.source.json"}
        assert {p.name for p in folder.iterdir()} == names
        assert osm.fetch_extract(PAGE, folder) == path
        assert len(provider.calls) == 2  # The file and its checksum, once.

    def test_a_wrong_checksum_leaves_nothing_behind(self, provider, tmp_path):
        provider.md5 = "0" * 32
        with pytest.raises(osm.SourceProblem, match="checksum"):
            osm.fetch_extract(PAGE, tmp_path / "sources")
        assert list((tmp_path / "sources").iterdir()) == []

    def test_a_file_that_is_not_an_extract_leaves_nothing_behind(self, provider, tmp_path):
        provider.data = b"<html>maintenance</html>"
        provider.md5 = hashlib.md5(provider.data, usedforsecurity=False).hexdigest()
        with pytest.raises(osm.SourceProblem, match="cannot be read"):
            osm.fetch_extract(PAGE, tmp_path / "sources")
        assert list((tmp_path / "sources").iterdir()) == []


class TestAge:
    """Expected days are counted by hand: 60 days before 27 December 2026 is 28 October,
    180 days before it is 30 June."""

    @pytest.mark.parametrize(
        ("kind", "event", "checked", "reason"),
        [
            (MOVE, date(2026, 6, 30), TODAY, ""),
            (MOVE, date(2026, 6, 29), TODAY, "old"),
            (VACANCY, date(2026, 10, 28), TODAY, ""),
            (VACANCY, date(2026, 10, 27), TODAY, "old"),
            (MOVE, TODAY, TODAY, ""),
            (MOVE, date(2026, 12, 28), TODAY, "planned"),
            (MOVE, date(2026, 12, 20), date(2026, 12, 19), "planned"),  # Read before the day.
            (MOVE, None, TODAY, "undated"),
            (VACANCY, None, TODAY, ""),  # Still listed when the page was read.
            (VACANCY, None, date(2026, 10, 28), ""),
            (VACANCY, None, date(2026, 10, 27), "undated"),
            (VACANCY, None, date(2026, 12, 28), "undated"),
            ("rumour", TODAY, TODAY, "not tracked"),
        ],
    )
    def test_boundaries(self, kind, event, checked, reason):
        assert why_not_fresh(kind, event, checked, TODAY, LIMITS) == reason

    def test_the_campaign_overrides_the_default(self):
        assert signal_age_limits({}) == LIMITS
        changed = {"outreach": {"signal_max_age_days": {MOVE: 30}}}
        assert signal_age_limits(changed) == {VACANCY: 60, MOVE: 30}
        with pytest.raises(ValidationError):
            signal_age_limits({"outreach": {"signal_max_age_days": {MOVE: -1}}})


class TestDetector:
    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            ("Die Beispiel GmbH hat am 1. Juli 2025 ihr neues Büro in Nürnberg bezogen.", "old"),
            ("Wir sind im Juni 2025 in unser neues Büro in Nürnberg umgezogen.", "old"),
            ("1. Juli 2025\nWir haben unser neues Büro in Nürnberg bezogen.", "old"),
            ("Am 30.06.2026 haben wir unser neues Büro in Nürnberg eröffnet.", ""),
            ("Am 29.06.2026 haben wir unser neues Büro in Nürnberg eröffnet.", "old"),
            ("Im Juni 2026 haben wir unser neues Büro in Nürnberg eröffnet.", "undated"),
            ("Wir haben unser neues Büro in Nürnberg bezogen.", "undated"),
            ("Ende des Jahres 2026 ziehen wir in unser neues Büro in Nürnberg um.", "undated"),
            ("2025\nWir werden 2026 ein neues Büro in Nürnberg eröffnen.", "planned"),
            ("Der Umzug nach Nürnberg wurde abgesagt.", "cancelled"),
        ],
    )
    def test_moves(self, text, reason):
        found = judged_signals(text, CITY, "news", TODAY, LIMITS)
        assert [s.reason for s in found] == [reason]

    @pytest.mark.parametrize(
        ("line", "reason", "event"),
        [
            ("Vollzeit", "", None),
            ("Veröffentlicht am 28.10.2026", "", date(2026, 10, 28)),
            ("Veröffentlicht am 27.10.2026", "old", date(2026, 10, 27)),
            ("Online seit: 1. April 2024", "old", date(2024, 4, 1)),
            ("Bewerbungsfrist 01.04.2026", "expired", None),
            ("Start 01.04.2024", "", None),  # Not a publication date.
        ],
    )
    def test_vacancies(self, line, reason, event):
        text = f"HR Manager (m/w/d) Nürnberg\n{line}"
        found = judged_signals(text, CITY, "career", TODAY, LIMITS)
        assert [(s.reason, s.event_date) for s in found] == [(reason, event)]

    def test_the_plain_detector_does_not_return_the_old_opening(self):
        text = "Die Beispiel GmbH hat am 1. Juli 2025 ihr neues Büro in Nürnberg bezogen."
        assert signals(text, CITY, "news", TODAY) == []
        assert len(signals(text, CITY, "news", date(2025, 7, 2))) == 1


class TestScoring:
    @pytest.mark.parametrize(
        ("kind", "age", "points"),
        [(MOVE, 180, 10), (MOVE, 181, 0), (MOVE, -1, 0), (MOVE, None, 0)]
        + [(VACANCY, 60, 10), (VACANCY, 61, 0), (VACANCY, None, 10)],
    )
    def test_only_a_current_signal_earns_points(
        self, campaign, make_site, prove, kind, age, points
    ):
        today = timezone.localdate()
        event = None if age is None else today - timedelta(days=age)
        prove(make_site(), "signal", kind, event_date=event, checked_on=today)
        result = run_campaign(campaign, "research").results.get()
        factor = next(f for f in result.factors if f["factor"] == "signals")
        assert (float(result.score), factor["points"]) == (points, points)
        assert Evidence.objects.count() == 1  # History stays on file.
        assert json.dumps(result.evidence).count(kind) == 1
        if not points:
            assert "not current" in factor["reason"]

    def test_a_cancelled_move_earns_nothing(self, campaign, make_site, prove):
        today = timezone.localdate()
        site = make_site()
        prove(site, "signal", MOVE, event_date=today, checked_on=today)
        prove(
            site,
            "signal",
            MOVE,
            event_date=today,
            checked_on=today,
            source_url="https://example.com/b",
            excerpt="Der Umzug nach Nürnberg wurde abgesagt.",
        )
        assert run_campaign(campaign, "research").results.get().score == 0
