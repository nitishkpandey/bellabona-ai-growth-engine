"""Pure scoring rules. Acceptance inputs and answers are read from tests/data/."""

import pytest

from crm.safety import external_action
from engines.lead_engine.scoring import SiteFacts, rank_key, score_site

VACANCY, MOVE = "office_or_hr_vacancy", "office_opening_or_move"


def facts(**values):
    return SiteFacts(**{"site_id": "x", "is_research": True, **values})


def points(result, factor):
    return next(f["points"] for f in result.factors if f["factor"] == factor)


@pytest.mark.parametrize("case_id", ["A01", "A02", "A03"])
def test_acceptance_size(case_id, cases, config):
    case = cases[case_id]
    config["min_employees_at_site"] = case["input"].get("minimum", 50)
    result = score_site(facts(site_staff=case["input"]["site_staff"]), config)
    assert result.size == case["expected"]["size"]


def test_acceptance_a04_group_canteen_is_no_lunch_gap(cases, config):
    result = score_site(facts(canteen=cases["A04"]["input"]["canteen"]), config)
    assert points(result, "lunch_gap") == cases["A04"]["expected"]["lunch_gap_points"]


def test_acceptance_a05_confirmed_dissatisfaction(cases, config):
    given = cases["A05"]["input"]
    result = score_site(
        facts(canteen=given["canteen"], lunch_dissatisfied=given["verified_dissatisfaction"]),
        config,
    )
    assert points(result, "lunch_gap") == cases["A05"]["expected"]["lunch_gap_points"]
    assert result.low_priority is False


def test_acceptance_a06_simulated_interest_never_qualifies(cases, config):
    given, expected = cases["A06"]["input"], cases["A06"]["expected"]
    result = score_site(
        facts(
            site_staff=120,
            canteen="no",
            attendance_confirmed=given["fit"],
            verified_buyer=given["named_buyer"],
            simulated_interest=given["simulated_booking"],
            genuine_interest=given["real_interest"],
        ),
        config,
    )
    assert result.eligibility == "eligible"
    assert result.qualified is expected["qualified"]
    assert result.external_actions == expected["external_actions"]


def test_acceptance_a07_approval_does_not_enable_live_mode(cases):
    given = cases["A07"]["input"]
    decision = external_action(approved=given["approved"], requested_mode=given["requested_mode"])
    assert decision.allowed is False
    assert decision.external_actions == cases["A07"]["expected"]["external_actions"]


def test_acceptance_a15_signal_grants_no_permission(cases, config):
    assert cases["A15"]["input"]["office_opening"] is True
    result = score_site(facts(signal_types=(MOVE,)), config)
    assert points(result, "signals") == 10
    assert result.outbound_allowed is cases["A15"]["expected"]["outbound_allowed"]


@pytest.mark.parametrize("case_id", ["A18", "A19"])
def test_acceptance_signal_types_count_once(case_id, cases, config):
    result = score_site(facts(signal_types=tuple(cases[case_id]["input"]["types"])), config)
    assert points(result, "signals") == cases[case_id]["expected"]["signal_points"]


def test_acceptance_a20_full_score_is_still_not_qualified(cases, config):
    given, expected = cases["A20"]["input"], cases["A20"]["expected"]
    result = score_site(
        facts(
            site_staff=given["site_staff"],
            canteen="no",
            attendance_confirmed=given["onsite_confirmed"],
            signal_types=tuple(given["types"]),
            verified_buyer=given["verified_buyer"],
            delivery_confirmed=given["delivery_confirmed"],
        ),
        config,
    )
    assert result.eligibility == "eligible"
    assert result.score == expected["score"]
    assert result.qualified is expected["qualified"]


def test_everything_unknown_scores_zero_with_a_reason_for_each_factor(config):
    result = score_site(facts(), config)
    assert result.score == 0
    assert result.eligibility == "review"
    assert [f["factor"] for f in result.factors] == [
        "local_size",
        "lunch_gap",
        "attendance",
        "signals",
        "buyer",
        "delivery",
    ]
    assert all(f["points"] == 0 and f["status"] == "unknown" for f in result.factors)
    assert all(f["reason"] for f in result.factors)


@pytest.mark.parametrize(
    ("staff", "size"),
    [(0, "exclude"), (49, "exclude"), (50, "pass"), (300, "pass"), (301, "exclude")],
)
def test_minimum_and_maximum_are_inclusive(staff, size, config):
    config["max_employees_at_site"] = 300
    assert score_site(facts(site_staff=staff), config).size == size


def test_changed_weights_change_points(config):
    config["weights"].update(local_size=5, signals=35)
    result = score_site(facts(site_staff=60, signal_types=(VACANCY,)), config)
    assert points(result, "local_size") == 5
    assert points(result, "signals") == 17.5


def test_signal_type_outside_campaign_scores_nothing(config):
    assert score_site(facts(signal_types=("funding",)), config).score == 0


def test_agency_listing_is_excluded_even_when_size_passes(config):
    result = score_site(facts(site_staff=90, agency_listing=True), config)
    assert (result.size, result.eligibility) == ("pass", "exclude")


def test_conflict_goes_to_review_and_earns_nothing(config):
    result = score_site(facts(site_staff=None, conflicts=("site_staff",)), config)
    assert (result.eligibility, result.score) == ("review", 0)
    assert result.factors[0]["status"] == "conflict"


def test_conflict_in_another_field_blocks_eligible(config):
    result = score_site(facts(site_staff=100, canteen="no", conflicts=("canteen",)), config)
    assert result.eligibility == "review"
    assert points(result, "lunch_gap") == 0


def test_documented_canteen_without_gap_is_low_priority(config):
    result = score_site(facts(site_staff=100, canteen="reported"), config)
    assert result.low_priority is True
    assert points(result, "lunch_gap") == 0


def test_known_industry_outside_target_needs_review_but_unknown_does_not(config):
    assert score_site(facts(site_staff=100, industry="transport"), config).eligibility == "review"
    assert score_site(facts(site_staff=100, industry="finance"), config).eligibility == "eligible"
    assert score_site(facts(site_staff=100), config).eligibility == "eligible"


FIT = {
    "site_staff": 100,
    "canteen": "no",
    "attendance_confirmed": True,
    "verified_buyer": True,
    "genuine_interest": True,
}


@pytest.mark.parametrize(
    ("change", "qualified"),
    [
        ({}, True),
        ({"canteen": "yes", "lunch_dissatisfied": True}, True),
        ({"delivery_confirmed": True}, True),
        ({"delivery_confirmed": False}, False),
        ({"attendance_confirmed": False}, False),
        ({"attendance_confirmed": None}, False),
        ({"canteen": "yes"}, False),
        ({"canteen": "yes", "lunch_dissatisfied": False}, False),
        ({"canteen": "reported"}, False),
        ({"canteen": "unknown"}, False),
        ({"conflicts": ("attendance",)}, False),
        ({"conflicts": ("canteen",)}, False),
        ({"conflicts": ("delivery",)}, False),
    ],
)
def test_qualification_needs_confirmed_fit(change, qualified, config):
    assert score_site(facts(**{**FIT, **change}), config).qualified is qualified


def test_qualification_needs_fit_buyer_and_genuine_interest_on_a_research_record(config):
    assert score_site(facts(**FIT), config).qualified is True
    for change in (
        {"site_staff": 10},
        {"site_staff": None},
        {"verified_buyer": False},
        {"genuine_interest": False},
        {"is_research": False},
    ):
        assert score_site(facts(**{**FIT, **change}), config).qualified is False


def test_rank_groups_first_then_score_then_priority_then_stable_id(config):
    rows = [
        facts(site_id="z-excluded", site_staff=10, delivery_confirmed=True, canteen="no"),
        facts(site_id="b-tie", site_staff=80),
        facts(site_id="a-tie", site_staff=80),
        facts(site_id="a-canteen", site_staff=80, canteen="yes"),
        facts(site_id="top", site_staff=80, canteen="no"),
        facts(site_id="unknown", canteen="no", delivery_confirmed=True),
    ]
    expected = ["top", "a-tie", "b-tie", "a-canteen", "unknown", "z-excluded"]
    for order in (rows, rows[::-1]):
        ranked = sorted((score_site(r, config) for r in order), key=rank_key)
        assert [r.site_id for r in ranked] == expected
