"""The launch plan's arithmetic, checked against numbers worked out by hand."""

import copy
import json
from decimal import Decimal as D
from math import prod

import pytest
from django.conf import settings

from planning.economics import (
    SCENARIOS,
    Model,
    PlanProblem,
    cost_per_lead,
    if_cost_doubles,
    required_volumes,
    split,
)


def same(value):
    return dict.fromkeys(SCENARIOS, value)


@pytest.fixture
def plan():
    """Round fixture numbers, unrelated to the real settings."""
    return {
        "plan": {"target_qualified": 10, "duration_days": 30, "ad_budget_eur": 1000},
        "engines": {"lead": "L", "outreach": "O", "creative": "C", "inbound": "I"},
        "labour_eur_per_hour": {"value": 60},
        "contingency": {"value": 0, "label": "Reserve"},
        "paid": [
            {
                "id": "search",
                "label": "Search",
                "budget_share": 1,
                "cost_per_click_eur": same(5),
                "clicks_available_per_30_days": same(1000),
                "click_rate": same(0.1),
                "completed_comparison": same(0.5),
                "enquiry": same(0.2),
                "qualified": same(0.25),
            }
        ],
        "referral": {
            "label": "Introductions",
            "requests_per_30_days": same(20),
            "introduced": same(0.5),
            "qualified": same(0.2),
        },
        "outbound": {
            "letter_label": "Letters",
            "call_label": "Calls",
            "suitable": same(0.5),
            "letter_eligible": same(1),
            "letter_reply": same(0.1),
            "letter_qualified": same(0.5),
            "call_eligible": same(0.2),
            "call_reached": same(0.5),
            "call_qualified": same(0.2),
        },
        "overlap": same(0),
        "costs": [
            {
                "id": "shared",
                "label": "Shared tool",
                "group": "tools",
                "kind": "cash",
                "frequency": "monthly",
                "eur": 10,
                "engines": ["lead", "outreach", "creative", "inbound"],
            },
            {
                "id": "follow_up",
                "label": "Talks",
                "group": "other",
                "kind": "labour",
                "frequency": "per_unit",
                "driver": "follow_ups",
                "minutes": 30,
            },
        ],
    }


MARKET = {"discovered": 400, "researched": 200, "ready": 40}


def test_m6_01_cost_per_lead():
    assert cost_per_lead(D(2000), 20) == D(100)


def test_m6_02_doubled_cost():
    doubled = if_cost_doubles(D(2000), 20, 20)
    assert doubled == {
        "cost_per_lead": D(200),
        "companies_at_same_spend": 10,
        "spend_for_target": D(4000),
        "extra_for_target": D(2000),
        "extra_for_forecast": D(2000),
    }


def test_m6_03_no_lead_has_no_cost_per_lead(plan):
    assert cost_per_lead(D(500), 0) is None
    assert if_cost_doubles(D(500), 0, 20) is None
    plan["paid"][0]["qualified"] = same(0)
    plan["referral"]["qualified"] = same(0)
    forecast = Model(plan, {}).forecast("base")
    assert (forecast.companies, forecast.cost_per_lead) == (0, None)
    assert (forecast.target_spend, forecast.target_cost_per_lead) == (None, None)
    assert forecast.costs.total() > 0


def test_m6_04_reverse_funnel():
    assert required_volumes(20, [D("0.25"), D("0.10"), D("0.80")]) == [80, 800, 1000]
    assert required_volumes(1, [D("0.3")]) == [4]


def test_m6_05_shared_cost_counts_once(plan):
    costs = Model(plan, MARKET).forecast("base").costs
    assert costs.total("tools") == D(10)
    monthly = costs.monthly(plan["engines"])
    assert monthly == dict.fromkeys(plan["engines"], D("2.50"))
    plan["costs"][0]["eur"] = 0.10
    plan["costs"][0]["engines"] = ["lead", "outreach", "creative"]
    monthly = Model(plan, MARKET).forecast("base").costs.monthly(plan["engines"])
    assert sum(monthly.values()) == D("0.10")


def test_a_hand_calculated_forecast(plan):
    forecast = Model(plan, MARKET).forecast("base")
    # 1000/5 = 200 clicks, 100 comparisons, 20 enquiries, 5 qualified.
    # 20 requests, 10 introductions, 2 qualified. 40 ready, 20 letters, 2 replies, 1 qualified.
    # 40 ready, 20 suitable, 4 callable, 2 conversations, 0.4 qualified.
    assert [c.companies for c in forecast.channels] == [5, 2, 1, D("0.4")]
    assert (forecast.expected, forecast.companies) == (D("8.4"), 8)
    # 20 + 10 + 2 + 2 talks of half an hour at 60 euros = 1020.
    assert [forecast.costs.total(g) for g in ("tools", "ads", "other")] == [10, 1000, 1020]
    assert forecast.cost_per_lead == D("253.75")  # 2030 / 8
    assert forecast.channel("search").impressions == 2000
    assert forecast.channel("search").ad_cost_per_lead == 200
    # Target 10 is 10/8.4 of the mix: 238.1 clicks, 23.8 requests, 47.6 ready.
    assert [c.needed for c in forecast.channels] == [239, 24, 48, 48]
    assert forecast.companies_to_discover == 240  # 48 ready companies at 40 of 200.
    assert forecast.beyond_limits == ["Introductions"]
    # 239 clicks 1195. Talks: 23.9 enquiries + 12 introductions + 2.4 replies + 2.4 calls = 40.7.
    assert forecast.target_spend == 2426  # 10 + 1195 + 40.7 * 30


def test_m6_06_parts_add_up_to_the_total():
    parts = split(D("100.01"), [D("0.2333"), D("0.2333"), D("0.2334"), D("0.3")])
    assert sum(parts) == D("100.01")
    with pytest.raises(PlanProblem, match="add up to 1"):
        split(D(1), [D("0.5"), D("0.4")])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda p: p["plan"].update(ad_budget_eur=-1), "ad_budget_eur cannot be negative"),
        (lambda p: p["plan"].update(target_qualified=0), "whole number from 1"),
        (lambda p: p["plan"].update(target_qualified=2.5), "whole number"),
        (lambda p: p["plan"].update(ad_budget_eur="NaN"), "must be a number"),
        (lambda p: p["plan"].update(ad_budget_eur=True), "must be a number"),
        (lambda p: p["plan"].update(duration_days="soon"), "must be a number"),
        (lambda p: p["paid"][0].update(enquiry=same(1.01)), "between 0 and 1"),
        (lambda p: p["paid"][0].update(enquiry=same(-0.1)), "cannot be negative"),
        (lambda p: p["paid"][0].update(cost_per_click_eur=same(0)), "above zero"),
        (lambda p: p["paid"][0].update(budget_share=0.9), "add up to 1"),
        (lambda p: p["outbound"].update(suitable=same(80)), "between 0 and 1"),
        (lambda p: p["referral"].update(requests_per_30_days=same(-5)), "cannot be negative"),
        (lambda p: p["costs"][0].update(eur=-3), "cannot be negative"),
        (lambda p: p["costs"][0].update(engines=["lead", "lead"]), "repeated engine"),
        (lambda p: p["costs"][0].update(group="misc"), "unknown group"),
        (lambda p: p["costs"][1].update(driver="guesses"), "unknown frequency or driver"),
    ],
)
def test_m6_07_impossible_values_are_refused(plan, change, message):
    change(plan)
    with pytest.raises(PlanProblem, match=message):
        Model(plan, MARKET).forecast("base")


def test_impossible_market_is_refused(plan):
    with pytest.raises(PlanProblem, match="above market researched"):
        Model(plan, {"discovered": 10, "researched": 5, "ready": 6})


def test_m6_08_a_stage_that_converts_nobody_is_infeasible(plan):
    assert required_volumes(20, [D("0.25"), D(0), D("0.8")]) is None
    plan["outbound"]["letter_reply"] = same(0)
    forecast = Model(plan, MARKET).forecast("base")
    assert forecast.discover_by_post_alone is None
    assert forecast.channel("letter").companies == 0
    assert forecast.companies == 7  # The other channels still count: 5 + 2 + 0.4.


def test_overlap_between_channels_counts_once(plan):
    plan["overlap"] = same(0.25)
    forecast = Model(plan, MARKET).forecast("base")
    assert (forecast.expected, forecast.companies) == (D("6.3"), 6)


def test_clicks_stop_at_the_available_number(plan):
    plan["paid"][0]["clicks_available_per_30_days"] = same(100)
    forecast = Model(plan, MARKET).forecast("base")
    assert forecast.costs.total("ads") == 500
    assert forecast.unspent_ads == 500
    plan["plan"]["duration_days"] = 60
    longer = Model(plan, MARKET).forecast("base")
    assert longer.channel("search").stages[0].volume == 200
    assert longer.costs.total("tools") == 20
    assert longer.costs.monthly(plan["engines"])["lead"] == D("2.50")


def test_an_unknown_market_gives_no_outbound_forecast(plan):
    forecast = Model(plan, {"discovered": None}).forecast("base")
    assert forecast.channel("letter").companies == 0
    assert forecast.channel("letter").limit is None
    assert (forecast.companies_to_discover, forecast.discover_by_post_alone) == (None, None)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_real_settings_are_consistent(scenario):
    path = settings.BASE_DIR / "planning" / "assumptions.json"
    real = json.loads(path.read_text(encoding="utf-8"))
    before = copy.deepcopy(real)
    forecast = Model(real, real["markets"][0]).forecast(scenario)
    costs = forecast.costs
    assert sum(costs.total(g) for g in ("tools", "ads", "other")) == costs.total()
    assert sum(costs.total(kind=k) for k in ("cash", "labour", "in_kind")) == costs.total()
    assert 0 <= forecast.unspent_ads < D(real["plan"]["ad_budget_eur"])
    shared = [x.monthly for x in costs.lines if x.engines]
    assert sum(costs.monthly(real["engines"]).values()) == sum(shared)
    assert real == before


@pytest.fixture
def mixed(plan):
    """Two ad channels, a reserve and every kind of volume cost."""
    first = plan["paid"][0]
    first["budget_share"] = 0.6
    second = {**first, "id": "social", "label": "Social", "budget_share": 0.4}
    second |= {"cost_per_click_eur": same(2), "qualified": same(0.1)}
    plan["paid"].append(second)
    plan["contingency"] = {"value": 0.1, "label": "Reserve"}
    plan["outbound"]["letter_eligible"] = same(0.75)
    for driver, euros in (("researched", 1), ("ready", 2), ("letters", 3), ("calls", 5)):
        plan["costs"].append(
            {
                "id": driver, "label": driver, "group": "other", "kind": "cash",
                "frequency": "per_unit", "driver": driver, "eur": euros, "engines": ["lead"],
            }
        )  # fmt: skip
    plan["costs"].append(
        {
            "id": "ad_work", "label": "Ad work", "group": "other", "kind": "labour",
            "frequency": "monthly", "minutes": 60, "only_with_ads": True,
        }
    )  # fmt: skip
    return plan


def test_every_cost_driver_by_hand(mixed):
    model = Model(mixed, MARKET)
    forecast = model.forecast("base")
    # 600/5 = 120 clicks, 12 enquiries, 3 leads. 400/2 = 200 clicks, 20 enquiries, 2 leads.
    # 2 from introductions. 15 letters, 1.5 replies, 0.75. 4 calls, 2 conversations, 0.4.
    assert forecast.expected == D("8.15")
    costs = {line.id: line.total for line in forecast.costs.lines}
    assert costs == {
        "search": 600, "social": 400, "shared": 10, "researched": 0,
        "follow_up": 1365,  # 45.5 talks (12 + 20 + 10 + 1.5 + 2) at 30 euros.
        "ready": 80, "letters": 45, "calls": 20, "ad_work": 60,
        "contingency": 158,  # A tenth of 1580, without the ads.
    }  # fmt: skip
    assert forecast.costs.total() == 2738
    # Target 10 is 10/8.15 of the mix, in whole units: 148 and 246 clicks, 25 requests, 50 ready.
    assert [c.needed for c in forecast.channels] == [148, 246, 25, 50, 50]
    assert forecast.companies_to_discover == 250  # 50 of them not yet researched.
    # Ads 740 + 492 = 1232. Talks 14.8 + 24.6 + 12.5 + 1.875 + 2.5 = 56.275, so 1688.25.
    # Ready 100, letters 18.75 * 3 = 56.25, calls 25, research 50, ad work 60, tool 10.
    # Without ads 1989.50, a tenth of it 198.95.
    assert forecast.target_spend == D("3420.45")


def test_a_batch_is_not_multiplied_by_a_short_plan(mixed):
    """41 companies checked in a seven-day plan are one batch, not four a month."""
    per_month = []
    for days in (7, 30, 60):
        mixed["plan"]["duration_days"] = days
        per_month.append(Model(mixed, MARKET).forecast("base").costs.monthly(mixed["engines"]))
    assert per_month[0] == per_month[1] == per_month[2]
    assert per_month[0]["lead"] == D("147.50")  # 80 + 45 + 20 and a quarter of 10.


def test_most_possible_uses_every_channel_at_its_own_limit(plan):
    forecast = Model(plan, MARKET).forecast("base")
    # 1000 clicks give 25, 20 requests 2, 80 possible companies (400 * 40/200) 2 and 0.8.
    assert forecast.most_possible == 29


@pytest.mark.parametrize("companies", range(1, 40))
def test_doubling_the_cost_halves_the_companies(companies):
    doubled = if_cost_doubles(D("4834.22"), companies, 20)
    assert doubled is not None
    assert doubled["companies_at_same_spend"] == companies // 2


def test_no_ads_need_no_ad_work(mixed):
    mixed["plan"]["ad_budget_eur"] = 0
    costs = {x.id: x.total for x in Model(mixed, MARKET).forecast("base").costs.lines}
    assert (costs["search"], costs["social"], costs["ad_work"]) == (0, 0, 0)


@pytest.mark.parametrize("rates", [(41, 120), (40, 120), (1, 3), (120, 120)])
def test_ready_companies_and_discovery_are_exact(plan, rates):
    """No rounding error may add or lose a company, whatever the readiness rate."""
    ready, researched = rates
    market = {"discovered": 2 * researched, "researched": researched, "ready": ready}
    model = Model(plan, market)
    assert model.forecast("base").channel("letter").limit == 2 * ready
    assert model.companies_to_find(ready) == researched
    assert model.companies_to_find(2 * ready) == 2 * researched


def test_volumes_for_the_target_really_reach_it(mixed):
    forecast = Model(mixed, MARKET).forecast("base")
    reached = sum((c.needed or 0) * prod(c.rates) for c in forecast.channels)
    assert reached >= 10


def test_route_is_the_smallest_ad_budget_within_all_limits(plan):
    plan["plan"]["target_qualified"] = 12
    model = Model(plan, MARKET)
    route = model.route("base")
    # 3.4 leads come without ads. 8.6 more need 344 clicks at 5 euros.
    assert (route.ad_budget, route.forecast.companies) == (1720, 12)
    assert model.forecast("base", D(1719)).companies == 11
    assert route.forecast.costs.total("ads") == 1720


def test_no_route_beyond_the_limits(plan):
    plan["plan"]["target_qualified"] = 12
    plan["paid"][0]["clicks_available_per_30_days"] = same(300)
    route = Model(plan, MARKET).route("base")
    assert route.ad_budget is None
    assert route.forecast.companies == 10  # 7.5 + 3.4 = 10.9 with all 300 clicks.
    assert route.forecast.channel("search").stages[0].volume == 300


def test_every_scenario_states_money_and_capacity_separately(plan):
    plan["plan"]["target_qualified"] = 12
    states = {}
    for clicks in (1000, 300):
        plan["paid"][0]["clicks_available_per_30_days"] = same(clicks)
        for budget in (1000, 2000):
            plan["plan"]["ad_budget_eur"] = budget
            found = Model(plan, MARKET).feasibility("base")
            states[clicks, budget] = (
                found["enough_money"], found["enough_capacity"],
                found["shortfall_at_budget"], found["shortfall_at_capacity"],
            )  # fmt: skip
    assert states == {
        (1000, 1000): (False, True, 4, 0),
        (1000, 2000): (True, True, 0, 0),
        (300, 1000): (False, False, 4, 2),
        (300, 2000): (False, False, 2, 2),
    }


REVIEWED = {"researched": 120, "ready": 41}


def test_the_reviewed_ad_budget_of_2200():
    """The sensitivity with ads from day one: 1, 7 and 20 companies."""
    path = settings.BASE_DIR / "planning" / "assumptions.json"
    real = json.loads(path.read_text(encoding="utf-8"))
    real["markets"][0] |= REVIEWED  # The research on file changes, this example does not.
    real["weeks"][0]["ads"] = 0.01
    model = Model(real, real["markets"][0])
    found = {name: model.forecast(name, D(2200)) for name in SCENARIOS}
    assert [f.companies for f in found.values()] == [1, 7, 20]
    assert found["optimistic"].costs.total() == D("7013.20")
    route = model.route("optimistic")
    assert route.ad_budget is not None and route.ad_budget <= 2200
    for channel in found["optimistic"].channels:
        assert channel.limit is None or channel.stages[0].volume <= channel.limit


def test_ads_only_earn_clicks_on_the_days_they_run(plan):
    """30 days in four phases, ads from the second one: 23 of 30 days, 383 of 500 clicks."""
    shares = ((0.2333, 0), (0.2333, 0.25), (0.2334, 0.35), (0.3, 0.4))
    plan["weeks"] = [{"share": share, "ads": ads} for share, ads in shares]
    plan["paid"][0]["clicks_available_per_30_days"] = same(500)
    model = Model(plan, MARKET)
    assert (model.phase_ends, model.ad_days) == ([7, 14, 21, 30], 23)
    assert model.forecast("base").channel("search").limit == 383
    plan["weeks"][3]["ads"], plan["weeks"][2]["ads"] = 0, 0.75
    assert Model(plan, MARKET).ad_days == 14


def test_introductions_needed_for_the_target(plan):
    """Without them 5 leads from ads, 1 from letters, 0.4 from calls. A request brings 0.1."""
    forecast = Model(plan, MARKET).by_introductions("base")
    assert forecast is not None
    assert forecast.channel("referral").stages[0].volume == 36
    assert forecast.companies == 10
    assert forecast.channel("referral").limit == 20
    # Talks are priced: 16 more requests, 8 more talks of half an hour.
    now = Model(plan, MARKET).forecast("base")
    assert forecast.costs.total() - now.costs.total() == 8 * 30
    plan["referral"]["introduced"] = same(0)
    assert Model(plan, MARKET).by_introductions("base") is None


def test_the_same_ad_budget_on_the_23_days_ads_really_run():
    """The first week has no ads, so search sells 191 clicks in the base case and not 250."""
    path = settings.BASE_DIR / "planning" / "assumptions.json"
    real = json.loads(path.read_text(encoding="utf-8"))
    real["markets"][0] |= REVIEWED
    model = Model(real, real["markets"][0])
    assert model.ad_days == 23
    assert model.forecast("base").channel("search").limit == 191
    assert [model.forecast(name, D(2200)).companies for name in SCENARIOS] == [1, 6, 19]
    assert [model.forecast(name).companies for name in SCENARIOS] == [1, 6, 15]
