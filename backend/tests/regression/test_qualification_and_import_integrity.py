"""Defects found in independent review. Each test failed before its fix."""

import json

import pytest
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction

from crm.models import Contact, Site
from engines.lead_engine.export import safe_cell
from engines.lead_engine.verification import run_campaign


def only_result(campaign, data_class="research"):
    return run_campaign(campaign, data_class).results.get()


def test_conflicting_interest_never_qualifies(campaign, make_site, prove):
    site = make_site(site_staff=100, canteen="no", attendance_confirmed=True)
    prove(site, "site_staff", "100")
    prove(site, "canteen", "no")
    prove(site, "attendance", "yes")
    Contact.objects.create(
        company=site.company,
        name="Test Person",
        role="Office",
        persona=campaign.persona,
        lunch_authority="confirmed",
        source_url="https://example.com/t",
        checked_on="2026-12-27",
    )
    prove(site, "genuine_interest", "yes")
    assert only_result(campaign).qualified is True
    prove(site, "genuine_interest", "no", source_url="https://example.com/b")
    result = only_result(campaign)
    assert (result.qualified, result.eligibility) == (False, "review")


@pytest.mark.parametrize(
    "change", [{"agency_listing_for_client": True}, {"company_id": "other"}, {"site_staff": 120}]
)
def test_changed_synthetic_row_is_reported(change, campaign, development_file):
    call_command("import_development", development_file({}))
    with pytest.raises(CommandError, match="q: differs"):
        call_command("import_development", development_file(change))
    assert Site.objects.get().site_staff == 90


@pytest.mark.parametrize("missing", ["site_staff", "agency_listing_for_client"])
def test_missing_synthetic_field_is_unknown_and_reviewed(missing, campaign, development_file):
    call_command("import_development", development_file({missing: ...}))
    assert only_result(campaign, "synthetic").eligibility == "review"


def test_contradictory_agency_flags_go_to_review_without_losing_other_rows(
    campaign, development_file
):
    path = development_file({}, {"agency_listing_for_client": True}, {"site_id": "ok"})
    call_command("import_development", path)
    outcome = dict(
        run_campaign(campaign, "synthetic").results.values_list("site_ref", "eligibility")
    )
    assert outcome == {"q": "review", "ok": "eligible"}


def test_blank_optional_csv_fields_stay_unknown(campaign, sites_file):
    call_command(
        "import_sites",
        sites_file(canteen="", public_executive="", role="", evidence_scope="", meal_source=""),
    )
    site = Site.objects.get(site_id="datev-pa")
    assert site.canteen == "unknown"
    assert not site.company.contacts.exists()
    assert set(site.evidence.values_list("field", flat=True)) == {
        "city_staff_band",
        "listed_address",
    }


def test_reported_canteen_contradicted_by_evidence_goes_to_review(campaign, make_site, prove):
    site = make_site(site_staff=100, canteen="reported")
    prove(site, "site_staff", "100")
    prove(site, "canteen", "no")
    result = only_result(campaign)
    assert result.eligibility == "review"
    assert next(f for f in result.factors if f["factor"] == "lunch_gap")["status"] == "conflict"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('Foo;=HYPERLINK("x")', 'Foo;\'=HYPERLINK("x")'),
        ("Foo; @x", "Foo; '@x"),
        ("a\t=1", "a\t'=1"),
        ("a\n+1", "a\n'+1"),
        ("Hof 6-14; Tor 2", "Hof 6-14; Tor 2"),
    ],
)
def test_formula_after_another_separator_is_neutralised(value, expected):
    assert safe_cell(value) == expected


def test_kept_reviewer_values_are_announced(research, sites_file, run_command):
    out = run_command("import_sites", sites_file(staff_at_this_address="120", canteen="no"))
    assert "datev-pa" in out
    assert "site_staff" in out
    assert "canteen" in out
    site = Site.objects.get(site_id="datev-pa")
    assert (site.site_staff, site.canteen) == (None, "unknown")


def test_region_changed_in_the_file_does_not_claim_coverage(research, config, tmp_path):
    path = tmp_path / "campaign.json"
    path.write_text(json.dumps({**config, "region": "Oberbayern"}))
    call_command("import_campaign", str(path), update=True)
    research.refresh_from_db()
    run = run_campaign(research, "research")
    assert run.coverage_warning
    assert run.results.count() == 0


def test_company_cannot_change_data_class_under_its_sites(campaign, make_site):
    company = make_site().company
    company.data_class = "synthetic"
    with pytest.raises(ValidationError):
        company.save()


@pytest.mark.parametrize("table", ["crm_scoreresult", "crm_campaignrun"])
def test_database_refuses_raw_deletion_of_history(table, research):
    run_campaign(research, "research")
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic():
        connection.cursor().execute(f"DELETE FROM {table}")  # noqa: S608 - fixed table names


def test_unproven_dissatisfaction_earns_nothing(campaign, make_site, prove):
    site = make_site(canteen="yes", lunch_dissatisfied=True)
    assert only_result(campaign).score == 0
    prove(site, "lunch_dissatisfaction", "yes")
    assert only_result(campaign).score == 25


def test_acceptance_a04_group_canteen_evidence_changes_nothing(cases, campaign, make_site, prove):
    given = cases["A04"]["input"]
    prove(
        make_site(canteen=given["canteen"]),
        "canteen",
        "yes" if given["group_has_canteen"] else "no",
        scope="group",
    )
    result = only_result(campaign)
    factor = next(f for f in result.factors if f["factor"] == "lunch_gap")
    assert factor["points"] == cases["A04"]["expected"]["lunch_gap_points"]
    assert result.low_priority is False
