import pytest
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone

from crm.models import Campaign, CampaignRun, Company, Contact, Evidence, ScoreResult, Site
from engines.lead_engine.verification import run_campaign


def factor(result, name):
    return next(f for f in result.factors if f["factor"] == name)


def test_neighbouring_town_found_for_this_campaign_is_included(campaign, make_site):
    make_site("fuerth-1", city="Fürth")
    assert run_campaign(campaign, "research").results.get().city == "Fürth"


def test_radius_is_declared_unchecked(research):
    assert any("25 km" in note for note in run_campaign(research, "research").notes)


def test_site_and_company_must_share_a_data_class(campaign):
    company = Company.objects.create(company_id="x", name="X", data_class="synthetic")
    with pytest.raises(ValidationError):
        Site.objects.create(
            site_id="x", company=company, data_class="research", city="A", search_city="A"
        )


def test_value_without_verified_evidence_scores_nothing(campaign, make_site):
    make_site(site_staff=120, canteen="no")
    result = run_campaign(campaign, "research").results.get()
    assert (result.size, result.score) == ("review", 0)
    assert "without verified" in factor(result, "local_size")["reason"]
    assert "without verified" in factor(result, "lunch_gap")["reason"]


def test_verified_facts_score_through_the_database(campaign, make_site, prove):
    site = make_site(
        site_staff=85, canteen="no", attendance_confirmed=True, delivery_confirmed=True
    )
    prove(site, "site_staff", "85")
    prove(site, "canteen", "no")
    prove(site, "attendance", "yes")
    prove(site, "delivery", "yes")
    today = timezone.localdate()  # Read on the day of the move, whenever the test runs.
    prove(site, "signal", "office_or_hr_vacancy", checked_on=today)
    other = "https://example.com/b"
    prove(site, "signal", "office_or_hr_vacancy", checked_on=today, source_url=other)
    prove(site, "signal", "office_opening_or_move", event_date=today, checked_on=today)
    Contact.objects.create(
        company=site.company,
        name="Test Person",
        role="Office Manager",
        persona="Office Manager",
        lunch_authority="confirmed",
        source_url="https://example.com/team",
        checked_on="2026-12-27",
    )
    result = run_campaign(campaign, "research").results.get()
    assert (result.score, result.eligibility, result.qualified) == (100, "eligible", False)
    assert "Test Person" not in str(result.factors) + str(result.evidence)

    prove(site, "genuine_interest", "yes")
    assert run_campaign(campaign, "research").results.get().qualified is True

    campaign.persona = "CFO"
    campaign.save()
    changed = run_campaign(campaign, "research").results.get()
    assert factor(changed, "buyer")["points"] == 0
    assert "CFO" in factor(changed, "buyer")["reason"]


@pytest.mark.parametrize(
    "change", [{"scope": "group"}, {"scope": "city"}, {"confidence": "reported"}]
)
def test_wider_scope_or_weaker_proof_does_not_verify_site_staff(change, campaign, make_site, prove):
    prove(make_site(site_staff=120), "site_staff", "120", **change)
    assert run_campaign(campaign, "research").results.get().size == "review"


def test_two_sources_disagreeing_goes_to_review(campaign, make_site, prove):
    site = make_site(site_staff=180)
    prove(site, "site_staff", "180")
    prove(site, "site_staff", "80", confidence="reported", source_url="https://example.com/b")
    result = run_campaign(campaign, "research").results.get()
    assert (result.eligibility, result.score) == ("review", 0)
    assert factor(result, "local_size")["status"] == "conflict"


def test_signal_from_another_location_does_not_count(campaign, make_site, prove):
    prove(make_site(), "signal", "office_opening_or_move", scope="group")
    assert run_campaign(campaign, "research").results.get().score == 0


def test_duplicate_evidence_is_refused(campaign, make_site, prove):
    site = make_site()
    prove(site, "canteen", "no")
    with pytest.raises((ValidationError, IntegrityError)):
        prove(site, "canteen", " NO ")
    assert Evidence.objects.count() == 1


@pytest.mark.parametrize(
    "values",
    [
        {"value": "lots"},
        {"value": "-5"},
        {"source_url": ""},
        {"source_url": "javascript:alert(1)"},
    ],
)
def test_unusable_evidence_is_refused(values, campaign, make_site, prove):
    with pytest.raises(ValidationError):
        prove(make_site(), "site_staff", **{"value": "50", **values})


def test_runs_and_results_cannot_be_changed_or_deleted(research):
    run = run_campaign(research, "research")
    result = run.results.first()
    for record in (run, result):
        with pytest.raises(ValidationError):
            record.save()
        with pytest.raises(ValidationError):
            record.delete()
    for queryset in (CampaignRun.objects.all(), ScoreResult.objects.all()):
        with pytest.raises(ValidationError):
            queryset.delete()
    # The database itself refuses updates, including ones that bypass the model.
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic():
        ScoreResult.objects.update(score=100)
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic():
        CampaignRun.objects.update(settings={})


def test_live_mode_is_blocked_everywhere(campaign):
    campaign.mode = "live"
    with pytest.raises(ValidationError):
        campaign.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        Campaign.objects.update(mode="live")
    with pytest.raises(ValidationError):
        run_campaign(campaign, "research")
    assert CampaignRun.objects.count() == 0


def test_unsaved_edits_are_not_run(campaign):
    campaign.min_employees_at_site = 999
    assert run_campaign(campaign, "research").settings["min_employees_at_site"] == 50
