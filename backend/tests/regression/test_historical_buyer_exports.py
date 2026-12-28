"""Extra cases requested in the independent review of milestone 1."""

import csv
import io

import pytest

from crm.models import Contact
from engines.lead_engine.export import run_to_csv
from engines.lead_engine.verification import run_campaign


@pytest.fixture
def two_buyers(campaign, make_site):
    site = make_site()

    def buyer(persona, authority="confirmed"):
        return Contact.objects.create(
            company=site.company,
            name=f"{persona} Person",
            role=persona,
            persona=persona,
            lunch_authority=authority,
            source_url="https://example.com/t",
            checked_on="2026-12-27",
        )

    return buyer("CFO"), buyer(campaign.persona)


def exported(run):
    return next(csv.DictReader(io.StringIO(run_to_csv(run).lstrip("\ufeff"))))


def test_export_follows_the_persona_frozen_in_the_run(campaign, two_buyers):
    cfo, office_manager = two_buyers
    old = run_campaign(campaign, "research")
    campaign.persona = "CFO"
    campaign.save()
    new = run_campaign(campaign, "research")
    assert (exported(old)["contact_name"], exported(old)["contact_match"]) == (
        office_manager.name,
        "matched",
    )
    assert (exported(new)["contact_name"], exported(new)["contact_match"]) == (cfo.name, "matched")


def test_erased_buyer_stays_erased_and_the_fallback_is_labelled(campaign, two_buyers):
    cfo, office_manager = two_buyers
    run = run_campaign(campaign, "research")
    office_manager.delete()
    row = exported(run)
    assert (row["contact_name"], row["contact_match"]) == (cfo.name, "unmatched")
    assert office_manager.name not in run_to_csv(run)
    cfo.delete()
    assert (exported(run)["contact_name"], exported(run)["contact_match"]) == ("unknown", "none")


def test_unconfirmed_contact_with_the_right_persona_is_not_a_match(campaign, two_buyers):
    cfo, office_manager = two_buyers
    office_manager.lunch_authority = "unconfirmed"
    office_manager.save()
    row = exported(run_campaign(campaign, "research"))
    assert (row["contact_name"], row["contact_match"]) == (cfo.name, "unmatched")


@pytest.mark.parametrize(("values", "expected"), [(["yes"], "eligible"), ([], "eligible")])
def test_reported_canteen_without_contradiction_is_not_a_conflict(
    values, expected, campaign, make_site, prove
):
    site = make_site(site_staff=100, canteen="reported")
    prove(site, "site_staff", "100")
    prove(site, "canteen", "no", scope="group")
    for value in values:
        prove(site, "canteen", value)
    result = run_campaign(campaign, "research").results.get()
    assert (result.eligibility, result.low_priority) == (expected, True)
