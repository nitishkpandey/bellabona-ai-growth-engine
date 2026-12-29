"""Employer costs of three lunch options. Expected amounts are worked out by hand."""

from decimal import Decimal as D

import pytest
from django.utils import translation

from engines.inbound_engine.calculator import Option, Workplace, compare, find_break_even
from inbound.templatetags.page_numbers import euro, number

OFFICE = Workplace(200, D(60), D(50), 20)
CANTEEN = Option("canteen", D(3000), D(1))
DELIVERY = Option("delivery", D(0), D(3))
ALLOWANCE = Option("allowance", D(0), D("3.5"))


def test_acceptance_a08_daily_meals_and_monthly_subsidy(cases):
    given, expected = cases["A08"]["input"], cases["A08"]["expected"]
    office = Workplace(
        given["headcount"],
        D(given["attendance_percent"]),
        D(given["participation_percent"]),
        given["days"],
    )
    [costs] = compare(office, [Option("x", D(0), D(given["subsidy_cents"]) / 100)]).costs
    assert office.daily_meals == expected["daily_meals"]
    assert costs.monthly * 100 == expected["monthly_subsidy_cents"]
    assert costs.annual == 43200


def test_acceptance_a21_all_three_options_and_the_break_even(cases):
    given, expected = cases["A21"]["input"], cases["A21"]["expected"]
    assert OFFICE.monthly_meals == given["meals"]
    keys = ("canteen", "delivery", "allowance")
    options = [
        Option(key, D(given[f"{key}_fixed_cents"]) / 100, D(given[f"{key}_per_meal_cents"]) / 100)
        for key in keys
    ]
    result = compare(OFFICE, options)
    assert [c.monthly * 100 for c in result.costs] == [expected[f"{key}_cents"] for key in keys]
    assert result.break_evens[0].meals == expected["break_even_canteen_vs_delivery_meals"]


def test_every_figure_of_the_example():
    result = compare(OFFICE, [CANTEEN, DELIVERY, ALLOWANCE])
    # Per person eating: 4200/60, 3600/60, 4200/60.
    assert [(c.monthly, c.annual, c.per_participant) for c in result.costs] == [
        (4200, 50400, 70),
        (3600, 43200, 60),
        (4200, 50400, 70),
    ]
    assert [(c.more_than_lowest, c.lowest) for c in result.costs] == [
        (600, False),
        (0, True),
        (600, False),
    ]
    first, second, third = result.break_evens
    assert (first.meals, first.per_day, first.within_reach) == (1500, 75, True)
    assert (first.cheaper_below, first.cheaper_above) == ("delivery", "canteen")
    assert (second.meals, second.cheaper_above) == (1200, "canteen")  # 3000 / 2.5
    assert (third.meals, third.cheaper_above) == (None, "delivery")


def test_acceptance_a22_equal_costs_per_meal_have_no_single_break_even(cases):
    given = cases["A22"]["input"]
    one, other = (D(given[f"{key}_per_meal_cents"]) / 100 for key in ("canteen", "delivery"))
    found = find_break_even(Option("a", D(50), one), Option("b", D(0), other), OFFICE)
    assert (found.meals is not None) is cases["A22"]["expected"]["unique_break_even"]
    assert found.cheaper_above == "b"
    same = find_break_even(Option("a", D(5), one), Option("b", D(5), other), OFFICE)
    assert (same.meals, same.cheaper_above) == (None, None)


@pytest.mark.parametrize(
    ("first", "second", "cheaper"),
    [
        (Option("a", D(100), D(3)), Option("b", D(0), D(2)), "b"),  # Would cross at -100.
        (Option("a", D(0), D(2)), Option("b", D(100), D(3)), "a"),
        (Option("a", D(100), D(2)), Option("b", D(100), D(3)), "a"),  # Only equal at zero meals.
    ],
)
def test_no_break_even_at_or_below_zero_meals(first, second, cheaper):
    found = find_break_even(first, second, OFFICE)
    assert (found.meals, found.per_day, found.cheaper_above) == (None, None, cheaper)


def test_a_break_even_beyond_the_whole_team_is_marked():
    # 200 people on 20 days eat at most 4000 times. 9000 / 2 = 4500.
    assert not find_break_even(Option("a", D(9000), D(1)), DELIVERY, OFFICE).within_reach
    assert find_break_even(Option("a", D(8000), D(1)), DELIVERY, OFFICE).within_reach


def test_nobody_eating_leaves_fixed_costs_and_no_cost_per_person():
    result = compare(Workplace(200, D(60), D(0), 20), [CANTEEN, DELIVERY])
    assert [(c.monthly, c.per_participant) for c in result.costs] == [(3000, None), (0, None)]


def test_months_are_rounded_half_up_and_a_year_is_twelve_of_them():
    # 1 person, 50 % of 50 %, 1 day: 0.25 meals. 0.25 x 0.10 = 0.025, rounded up to 0.03.
    [costs] = compare(Workplace(1, D(50), D(50), 1), [Option("a", D(0), D("0.10"))]).costs
    assert (costs.monthly, costs.annual) == (D("0.03"), D("0.36"))
    # 33 x 33.3 % x 33.3 % x 21 = 76.846077 meals, x 3.33 = 255.897...
    [costs] = compare(Workplace(33, D("33.3"), D("33.3"), 21), [Option("a", D(0), D("3.33"))]).costs
    assert costs.monthly == D("255.90")


@pytest.mark.parametrize(
    "values",
    [(0, 60, 50, 20), (10, 101, 50, 20), (10, 60, 101, 20), (10, -1, 5, 20), (10, 60, 50, 0)],
)
def test_impossible_workplaces_are_refused(values):
    with pytest.raises(ValueError):
        Workplace(values[0], D(values[1]), D(values[2]), values[3])


def test_negative_costs_are_refused():
    for fixed, per_meal in ((-1, 0), (0, -1)):
        with pytest.raises(ValueError):
            Option("a", D(fixed), D(per_meal))


def test_german_numbers():
    with translation.override("de"):
        german_numbers()


def german_numbers():
    assert euro(D("1234567.5")) == "1.234.567,50\u00a0€"
    assert [number(n) for n in (D("1500"), D("75.50"), D("0.125"), D("0"), 100)] == [
        "1.500",
        "75,5",
        "0,13",
        "0",
        "100",
    ]
