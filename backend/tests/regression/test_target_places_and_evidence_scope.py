"""Hand-picked places stay apart, and evidence counts only for the place it describes."""

from datetime import date

import pytest

from crm.models import Site
from engines.lead_engine.canteen import canteen
from engines.lead_engine.enrichment import sampled
from engines.lead_engine.headcount import staff_claims
from engines.lead_engine.signals import signals
from engines.lead_engine.targets import import_targets
from tests.integration.test_discovery import extract  # noqa: F401
from tests.integration.test_targets import path, row  # noqa: F401

CITY = "Nürnberg"
TODAY = date(2026, 12, 27)


def test_identical_input_keeps_one_candidate(campaign, path):  # noqa: F811
    run = import_targets(campaign, [row(), row()], path)
    assert [item.status for item in sampled(run)] == ["employer"]


def test_long_street_preserves_two_locations(campaign, path):  # noqa: F811
    rows = [row(address=f"Friedrich-Alexander-Beispielstraße {n}") for n in (10, 12)]
    run = import_targets(campaign, rows, path)
    assert len(sampled(run)) == Site.objects.count() == 2


def test_group_total():
    assert not any(
        c.scope in ("site", "city")
        for c in staff_claims(
            "Wir beschäftigen weltweit 500 Menschen an 5 Standorten.", CITY, TODAY
        )
    )


def test_range_not_single_headcount():
    claims = staff_claims("Am Standort Nürnberg arbeiten 80 bis 120 Mitarbeitende.", CITY, TODAY)
    assert {c.value for c in claims if c.scope == "site"} != {120}


def test_subsidy_is_not_canteen():
    assert canteen("In Nürnberg bieten wir einen Essenszuschuss.", CITY)[0] == "unknown"


@pytest.mark.parametrize(
    ("text", "kind", "expected"),
    [
        ("Office Manager (m/w/d) Nürnberg", "career", True),
        ("HR Manager (m/w/d) Nürnberg – Bewerbungsfrist 01.04.2023", "career", False),
        ("Unser neues Büro in Nürnberg wird erst 2030 eröffnet.", "news", False),
        ("Der Umzug in unser neues Büro in Nürnberg wurde abgesagt.", "news", False),
        ("Am 10.12.2026 haben wir unser neues Büro in Nürnberg eröffnet.", "news", True),
        ("2019 wurde unser neues Büro in Nürnberg eröffnet.", "news", False),
    ],
)
def test_current_local_signals(text, kind, expected):
    assert any(s.scope == "city" for s in signals(text, CITY, kind, TODAY)) is expected


def test_city_total_cannot_complete_site(campaign, path):  # noqa: F811
    import csv
    import io

    from engines.lead_engine.enrichment import audit_sample, review_csv
    from engines.lead_engine.verification import run_campaign
    from tests.integration.test_audit import FakeWeb
    from tests.integration.test_targets import HOME, PAGES

    run = import_targets(campaign, [row()], path)
    pages = dict(PAGES)
    pages[HOME + "karriere/nuernberg"] = (
        "<p>In Nürnberg arbeiten 300 Mitarbeitende.</p><p>In Nürnberg haben wir eine Kantine.</p>"
    )
    audit_sample(run, FakeWeb(pages), extra_pages=5)
    scored = run_campaign(campaign, "research")
    text = review_csv(run, scored)
    result = next(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    assert "300 (city)" in result["staff_found"]
    assert result["fully_enriched"] == "no"
