"""Employer costs of three lunch options. Exact decimal arithmetic without Django or a database."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations

MONTHS = 12
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Workplace:
    """Who eats, and how often. Percentages run from 0 to 100."""

    headcount: int
    attendance_percent: Decimal
    participation_percent: Decimal
    working_days: int

    def __post_init__(self):
        if self.headcount < 1 or not 1 <= self.working_days <= 31:
            raise ValueError("Headcount and working days must be possible.")
        if not all(0 <= p <= 100 for p in (self.attendance_percent, self.participation_percent)):
            raise ValueError("Percentages run from 0 to 100.")

    @property
    def daily_meals(self) -> Decimal:
        """Also the average number of people who eat on a working day."""
        shares = Decimal(self.attendance_percent) * Decimal(self.participation_percent)
        return self.headcount * shares / 10_000

    @property
    def monthly_meals(self) -> Decimal:
        return self.daily_meals * self.working_days


@dataclass(frozen=True)
class Option:
    """One way to offer lunch. Both amounts are what the employer pays, in euros."""

    name: str
    fixed_monthly: Decimal
    per_meal: Decimal

    def __post_init__(self):
        if self.fixed_monthly < 0 or self.per_meal < 0:
            raise ValueError("Costs cannot be negative.")

    def cost(self, meals: Decimal) -> Decimal:
        return self.fixed_monthly + meals * self.per_meal


@dataclass(frozen=True)
class Costs:
    option: Option
    monthly: Decimal
    annual: Decimal
    per_participant: Decimal | None  # Per month. None when nobody eats.
    more_than_lowest: Decimal
    lowest: bool


@dataclass(frozen=True)
class BreakEven:
    """Where two options cost the same. Without a single positive point, meals is None."""

    first: str
    second: str
    meals: Decimal | None
    per_day: Decimal | None
    cheaper_below: str | None
    cheaper_above: str | None  # Without a crossing, the option that is always cheaper, if any.
    equal_at_zero: bool
    within_reach: bool  # Whether the headcount could ever eat this much.


@dataclass(frozen=True)
class Comparison:
    workplace: Workplace
    costs: list[Costs]
    break_evens: list[BreakEven]

    @property
    def tied(self) -> bool:
        """Several options share the lowest cost."""
        return sum(cost.lowest for cost in self.costs) > 1


def round_to_cents(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, ROUND_HALF_UP)


def find_break_even(first: Option, second: Option, workplace: Workplace) -> BreakEven:
    slope = first.per_meal - second.per_meal
    # The same as (F2 - F1) / (V1 - V2). Equal costs per meal never cross at a single point.
    meals = (second.fixed_monthly - first.fixed_monthly) / slope if slope else None
    if meals is None or meals <= 0:
        one, other = first.cost(Decimal(1)), second.cost(Decimal(1))
        always = None if one == other else (first if one < other else second).name
        return BreakEven(
            first.name,
            second.name,
            None,
            None,
            always,
            always,
            first.fixed_monthly == second.fixed_monthly,
            False,
        )
    below, above = (second, first) if slope < 0 else (first, second)
    return BreakEven(
        first.name,
        second.name,
        meals,
        meals / workplace.working_days,
        below.name,
        above.name,
        False,
        meals <= workplace.headcount * workplace.working_days,
    )


def compare(workplace: Workplace, options: list[Option]) -> Comparison:
    """Months are rounded to cents first, so that a year is exactly twelve times the month shown."""
    monthly = [round_to_cents(option.cost(workplace.monthly_meals)) for option in options]
    people = workplace.daily_meals
    costs = [
        Costs(
            option=option,
            monthly=month,
            annual=month * MONTHS,
            per_participant=round_to_cents(month / people) if people else None,
            more_than_lowest=month - min(monthly),
            lowest=month == min(monthly),
        )
        for option, month in zip(options, monthly, strict=True)
    ]
    pairs = [find_break_even(a, b, workplace) for a, b in combinations(options, 2)]
    return Comparison(workplace, costs, pairs)
