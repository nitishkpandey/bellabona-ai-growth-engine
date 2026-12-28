"""Offline checks for Milestone 2D. Place under backend/tests/regression."""

import csv
import json
from datetime import date

import pytest
from django.conf import settings

from discovery.models import Candidate, DiscoveryRun
from engines.lead_engine import shortlist, signals

TODAY = date(2026, 12, 27)


@pytest.fixture
def evaluate(campaign, tmp_path):
    run = DiscoveryRun.objects.create(
        campaign=campaign, city=campaign.city, region=campaign.region, radius_km=25, source={}
    )
    site = Candidate.objects.create(
        candidate_id="sample",
        run=run,
        name="Test",
        industry="technology",
        office_type="test",
        address="Testweg 1",
        city=campaign.city,
        distance_km=2,
        status="employer",
    )
    rules = json.loads(
        (settings.BASE_DIR / "engines/lead_engine/research_ranking.json").read_text()
    )

    def check(field=None, **changes):
        rows = []
        for key, value in [
            ("address", site.address),
            ("site_staff", "75"),
            ("contact", "Office Manager"),
            ("buyer_authority", "no"),
        ]:
            row = {
                "site_id": "sample",
                "field": key,
                "value": value,
                "scope": "site",
                "source_url": "https://example.org/team",
                "excerpt": value,
                "event_date": "",
                "checked_on": TODAY.isoformat(),
                "method": "manual",
                "person": "Erika Beispiel" if key == "contact" else "",
            }
            if key == field:
                row.update(changes)
            rows.append(row)
        path = tmp_path / "source.csv"
        with path.open("w", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        facts = shortlist.read_facts(path, {"sample"})
        return shortlist.assess(site, facts["sample"], campaign, rules, TODAY)

    return check


def test_named_contact_is_ready_for_research(evaluate):
    assert evaluate()["group"] == "ready"


@pytest.mark.parametrize(
    "field,changes",
    [
        ("contact", {"person": ""}),
        ("site_staff", {"scope": "company", "excerpt": "75 employees across four offices"}),
        ("address", {"value": "Other Street 9", "excerpt": "Other Street 9"}),
        ("site_staff", {"checked_on": "2027-01-05"}),
        ("site_staff", {"scope": "city"}),
        ("site_staff", {"value": "42-80"}),
    ],
)
def test_unsupported_readiness(evaluate, field, changes):
    try:
        row = evaluate(field, **changes)
    except shortlist.FactProblem:
        return
    assert row["group"] != "ready"


def test_negative_authority_is_not_positive_evidence(evaluate):
    row = evaluate()
    assert "buyer authority" in row["missing"]


@pytest.mark.parametrize("day,expected", [("1. Juli 2025", False), ("1. Dezember 2026", True)])
def test_move_age(day, expected):
    text = f"Am {day} haben wir unser neues Büro in Nürnberg eröffnet."
    assert bool(signals.signals(text, "Nürnberg", "news", TODAY)) == expected
