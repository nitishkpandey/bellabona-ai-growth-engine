"""Run from backend with pytest after copying into tests/regression/."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from planning.economics import Model, PlanProblem, split


@pytest.fixture
def inputs():
    return json.loads(Path("planning/assumptions.json").read_text())


def test_negative_weekly_allocation_is_rejected():
    with pytest.raises(PlanProblem):
        split(Decimal("100"), [Decimal("-0.1"), Decimal("1.1")])


def test_zero_ctr_cannot_buy_clicks(inputs):
    channel = inputs["paid"][0]
    channel["click_rate"]["base"] = 0
    try:
        forecast = Model(inputs, inputs["markets"][0]).forecast("base")
    except PlanProblem:
        return
    assert forecast.channel(channel["id"]).stages[0].volume == 0


def test_researched_cannot_exceed_discovered(inputs):
    market = inputs["markets"][0]
    market["discovered"] = market["researched"] - 1
    with pytest.raises(PlanProblem):
        Model(inputs, market).forecast("base")


def test_target_cost_respects_whole_ready_companies(inputs):
    model = Model(inputs, inputs["markets"][0])
    result = model.forecast("base")
    available = int(result.companies_to_discover * model.ready_rate)
    assert available >= result.channel("letter").needed
