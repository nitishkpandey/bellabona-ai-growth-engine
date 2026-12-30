"""The launch plan's arithmetic. Pure functions of the settings: no database, network or AI.

Money is in euros, net of VAT, as Decimal. Rates are fractions between 0 and 1. A forecast
counts whole companies and always rounds down; a required volume always rounds up.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation
from math import prod

SCENARIOS = ("conservative", "base", "optimistic")
GROUPS = ("tools", "ads", "other")
KINDS = ("cash", "labour", "in_kind")
MONTH = 30  # Days that one month of running costs covers.
CENT = Decimal("0.01")
ZERO, ONE = Decimal(0), Decimal(1)


class PlanProblem(Exception):
    """The settings cannot be used. The message names the value to correct."""


def amount(value, name: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise PlanProblem(f"{name} must be a number, not {value!r}.") from None
    if isinstance(value, bool) or not number.is_finite():
        raise PlanProblem(f"{name} must be a number, not {value!r}.")
    if number < 0:
        raise PlanProblem(f"{name} cannot be negative: {value}.")
    return number


def rate(value, name: str) -> Decimal:
    number = amount(value, name)
    if number > 1:
        raise PlanProblem(f"{name} must be between 0 and 1 (0% to 100%), not {value}.")
    return number


def whole(value, name: str, smallest: int = 0) -> int:
    number = amount(value, name)
    if number != number.to_integral_value() or number < smallest:
        raise PlanProblem(f"{name} must be a whole number from {smallest}, not {value}.")
    return int(number)


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def round_up(value: Decimal) -> int:
    return int(value.to_integral_value(ROUND_CEILING))


def round_down(value: Decimal) -> int:
    return int(value.to_integral_value(ROUND_FLOOR))


def cost_per_lead(spend: Decimal, companies: int) -> Decimal | None:
    """None without a qualified company: the cost is then undefined, not zero."""
    return cents(spend / companies) if companies else None


def required_volumes(target: int, rates: Iterable[Decimal]) -> list[int] | None:
    """Volumes needed before each stage, last stage first. None if a stage converts nobody."""
    volumes, needed = [], target
    for share in rates:
        if not needed:
            volumes.append(0)
            continue
        if not share:
            return None
        needed = round_up(needed / share)
        volumes.append(needed)
    return volumes


def split(total: Decimal, shares: list[Decimal]) -> list[Decimal]:
    """Divide money by shares that add up to 1. The parts always add up to the total."""
    if any(share < 0 for share in shares):
        raise PlanProblem("Shares cannot be negative.")
    if sum(shares) != 1:
        raise PlanProblem(f"Shares must add up to 1, not {sum(shares)}.")
    parts, given, used = [], ZERO, ZERO
    for share in shares:
        used += share
        until_here = cents(total * used)
        parts.append(until_here - given)
        given = until_here
    return parts


def if_cost_doubles(spend: Decimal, companies: int, target: int) -> dict | None:
    if not companies:
        return None
    doubled = 2 * spend / companies
    return {
        "cost_per_lead": cents(doubled),
        "companies_at_same_spend": companies // 2,
        "spend_for_target": cents(doubled * target),
        "extra_for_target": cents(max(doubled * target - spend, ZERO)),
        "extra_for_forecast": cents(spend),
    }


@dataclass(frozen=True)
class CostLine:
    id: str
    label: str
    group: str
    kind: str
    total: Decimal
    monthly: Decimal  # Zero for one-time costs. Volume costs: one planned batch a month.
    engines: tuple[str, ...]
    batch: bool = False  # Falls away when no new companies are added.


@dataclass(frozen=True)
class Costs:
    lines: list[CostLine]

    def total(self, group: str | None = None, kind: str | None = None) -> Decimal:
        return sum(
            (x.total for x in self.lines if group in (None, x.group) and kind in (None, x.kind)),
            ZERO,
        )

    def monthly(self, engines: Iterable[str]) -> dict[str, Decimal]:
        """Monthly cost of each engine. A shared cost is divided, so it counts once in the sum."""
        result = dict.fromkeys(engines, ZERO)
        for line in self.lines:
            if line.engines:
                even = [ONE / len(line.engines)] * (len(line.engines) - 1)
                parts = split(line.monthly, [*even, ONE - sum(even)])
                for engine, part in zip(line.engines, parts, strict=True):
                    result[engine] += part
        return result


@dataclass(frozen=True)
class Stage:
    name: str
    volume: Decimal
    share: Decimal | None  # Share of the stage before. None for the first stage.


@dataclass(frozen=True)
class Channel:
    id: str
    label: str
    stages: list[Stage]
    limit: int | None  # Highest first-stage volume assumed or known. None means unknown.
    ad_spend: Decimal = ZERO
    ad_cost_per_lead: Decimal | None = None
    impressions: int | None = None
    needed: int | None = None  # First-stage volume for the target. None: cannot be reached.

    @property
    def companies(self) -> Decimal:
        return self.stages[-1].volume

    @property
    def at_limit(self) -> Decimal:
        return prod(self.rates, start=Decimal(self.limit or 0))

    @property
    def rates(self) -> list[Decimal]:
        """Last stage first, as required_volumes expects them."""
        return [stage.share for stage in reversed(self.stages) if stage.share is not None]


@dataclass(frozen=True)
class Forecast:
    scenario: str
    channels: list[Channel]
    expected: Decimal  # After removing companies reached through two channels.
    companies: int
    costs: Costs
    cost_per_lead: Decimal | None
    unspent_ads: Decimal
    target_spend: Decimal | None
    target_cost_per_lead: Decimal | None
    companies_to_discover: int | None
    discover_by_post_alone: int | None
    most_possible: int  # With every channel at its own limit, funded or not.
    beyond_limits: list[str] = field(default_factory=list)

    def channel(self, name: str) -> Channel:
        for channel in self.channels:
            if channel.id == name:
                return channel
        raise PlanProblem(f"The settings lack the channel {name}.")


@dataclass(frozen=True)
class Route:
    ad_budget: int | None  # None: the target needs more than the ad channels can deliver.
    forecast: Forecast
    most: int  # Companies with every funded ad channel at its limit.


def _chain(first: str, volume: Decimal, steps: list[tuple[str, Decimal]]) -> list[Stage]:
    stages = [Stage(first, volume, None)]
    for name, share in steps:
        volume *= share
        stages.append(Stage(name, volume, share))
    return stages


class Model:
    """One set of settings for one city. Nothing is kept between forecasts."""

    def __init__(self, settings: dict, market: dict):
        self.settings, self.market = settings, market
        plan = settings["plan"]
        self.target = whole(plan["target_qualified"], "target_qualified", 1)
        self.days = whole(plan["duration_days"], "duration_days", 7)
        self.phase_ends = self._phase_ends()
        self.ad_days = self._ad_days()
        self.ad_budget = amount(plan["ad_budget_eur"], "ad_budget_eur")
        self.engines = tuple(settings["engines"])
        self.hour = amount(settings["labour_eur_per_hour"]["value"], "labour_eur_per_hour")
        self.contingency = rate(settings["contingency"]["value"], "contingency")
        self.ready = whole(market.get("ready") or 0, "market ready")
        researched = whole(market.get("researched") or 0, "market researched")
        if self.ready > researched:
            raise PlanProblem("market ready cannot be above market researched.")
        self.ready_rate = Decimal(self.ready) / researched if researched else ZERO
        self.researched = researched
        found = market.get("discovered")
        self.discovered = None if found is None else whole(found, "market discovered")
        if self.discovered is not None and researched > self.discovered:
            raise PlanProblem("market researched cannot be above market discovered.")
        if sum(amount(p["budget_share"], "budget_share") for p in settings["paid"]) != 1:
            raise PlanProblem("The budget_share values of the paid channels must add up to 1.")

    def _phase_ends(self) -> list[int]:
        """The last day of each phase."""
        ends, used = [], ZERO
        for phase in self.settings.get("weeks", []):
            used += amount(phase["share"], "phase share")
            ends.append(int((self.days * used).to_integral_value()))
        return ends

    def _ad_days(self) -> int:
        """Days on which ads run. People who search before that cannot click on them."""
        phases = self.settings.get("weeks", [])
        if not phases:
            return self.days
        starts = [0, *self.phase_ends]
        return sum(
            end - start
            for phase, start, end in zip(phases, starts, self.phase_ends, strict=False)
            if phase["ads"]
        )

    def _value(self, block: dict, key: str, scenario: str, check=rate) -> Decimal:
        return check(block[key][scenario], f"{block.get('id', '')} {key} ({scenario})".strip())

    def _paid(self, block: dict, scenario: str, ad_budget: Decimal) -> Channel:
        def value(key, check=rate):
            return self._value(block, key, scenario, check)

        price = value("cost_per_click_eur", amount)
        if not price:
            raise PlanProblem(f"{block['id']} cost_per_click_eur must be above zero.")
        budget = ad_budget * amount(block["budget_share"], "budget_share")
        limit = round_down(value("clicks_available_per_30_days", amount) * self.ad_days / MONTH)
        seen = value("click_rate")
        limit = limit if seen else 0  # Nobody clicks at 0%.
        clicks = min(round_down(budget / price), limit)
        stages = _chain(
            "clicks",
            Decimal(clicks),
            [
                ("comparisons", value("completed_comparison")),
                ("enquiries", value("enquiry")),
                ("qualified", value("qualified")),
            ],
        )
        per_click = stages[1].share * stages[2].share * stages[3].share  # type: ignore[operator]
        return Channel(
            block["id"],
            block["label"],
            stages,
            limit,
            ad_spend=cents(clicks * price),
            ad_cost_per_lead=cents(price / per_click) if per_click else None,
            impressions=round_up(clicks / seen) if seen else None,
        )

    def _direct(self, scenario: str, requests_made: int | None) -> list[Channel]:
        outbound, referral = self.settings["outbound"], self.settings["referral"]

        def value(key):
            return self._value(outbound, key, scenario)

        ready = Decimal(self.ready)
        suitable = ("suitable", value("suitable"))
        requests = self._value(referral, "requests_per_30_days", scenario, amount)
        limit = round_down(requests * self.days / MONTH)
        return [
            Channel(
                "referral",
                referral["label"],
                _chain(
                    "requests",
                    Decimal(limit if requests_made is None else requests_made),
                    [
                        ("introductions", self._value(referral, "introduced", scenario)),
                        ("qualified", self._value(referral, "qualified", scenario)),
                    ],
                ),
                limit,
            ),
            Channel(
                "letter",
                outbound["letter_label"],
                _chain(
                    "ready",
                    ready,
                    [
                        suitable,
                        ("letters", value("letter_eligible")),
                        ("replies", value("letter_reply")),
                        ("qualified", value("letter_qualified")),
                    ],
                ),
                self._ready_limit(),
            ),
            Channel(
                "call",
                outbound["call_label"],
                _chain(
                    "ready",
                    ready,
                    [
                        suitable,
                        ("callable", value("call_eligible")),
                        ("conversations", value("call_reached")),
                        ("qualified", value("call_qualified")),
                    ],
                ),
                self._ready_limit(),
            ),
        ]

    def _ready_limit(self) -> int | None:
        """Research-ready companies if every discovered one were researched."""
        if self.discovered is None:
            return None
        return self.discovered * self.ready // self.researched if self.researched else 0

    def companies_to_find(self, ready: int) -> int | None:
        """Companies to discover for this many ready ones. Whole numbers, so nothing is lost."""
        return -(-ready * self.researched // self.ready) if self.ready else None

    def _drivers(self, volumes: dict[str, list[Decimal]], researched: Decimal) -> dict:
        """What the variable costs depend on. A letter and a call can share one company."""
        paid = [volumes[block["id"]] for block in self.settings["paid"]]
        return {
            "researched": researched,
            "ready": max(volumes["letter"][0], volumes["call"][0]),
            "letters": volumes["letter"][2],
            "calls": volumes["call"][2],
            "referral_requests": volumes["referral"][0],
            "follow_ups": sum((v[2] for v in paid), ZERO)
            + volumes["letter"][3]
            + volumes["call"][3]
            + volumes["referral"][1],
        }

    def costs(self, ad_spend: dict[str, Decimal], drivers: dict[str, Decimal]) -> Costs:
        lines, months = [], Decimal(self.days) / MONTH
        for block in self.settings["paid"]:
            spend = ad_spend[block["id"]]
            lines.append(CostLine(block["id"], block["label"], "ads", "cash", spend, ZERO, ()))
        for item in self.settings["costs"]:
            name, often = item["id"], item["frequency"]
            engines = tuple(item.get("engines", ()))
            if item["group"] not in GROUPS or item["kind"] not in KINDS:
                raise PlanProblem(f"Cost {name} has an unknown group or kind.")
            if set(engines) - set(self.engines) or len(set(engines)) != len(engines):
                raise PlanProblem(f"Cost {name} names an unknown or repeated engine.")
            each = amount(item.get("eur", 0), f"{name} eur")
            each += amount(item.get("minutes", 0), f"{name} minutes") / 60 * self.hour
            if often == "monthly":
                quantity = months
            elif often == "once":
                quantity = ONE
            elif often == "per_unit" and item.get("driver") in drivers:
                quantity = drivers[item["driver"]]
            else:
                raise PlanProblem(f"Cost {name} has an unknown frequency or driver.")
            if item.get("only_with_ads") and not any(ad_spend.values()):
                quantity = ZERO
            total = cents(each * quantity)
            monthly = {"once": ZERO, "per_unit": total}.get(often, cents(each))
            lines.append(
                CostLine(
                    name,
                    item["label"],
                    item["group"],
                    item["kind"],
                    total,
                    monthly,
                    engines,
                    often == "per_unit",
                )
            )
        reserve = cents(sum((x.total for x in lines if x.group != "ads"), ZERO) * self.contingency)
        share = f"{(self.contingency * 100).normalize():f}% of all but ads"
        label = f"{self.settings['contingency']['label']} ({share})"
        lines.append(CostLine("contingency", label, "other", "cash", reserve, ZERO, ()))
        return Costs(lines)

    def _for_target(self, channels, scenario: str, expected: Decimal) -> tuple[list[Channel], dict]:
        """Scale today's channel mix to the target and price it with the same cost rules.

        This ignores the channels' limits; see route() for what can really be bought. Every
        channel starts with whole clicks, requests or companies. The later stages are averages,
        so a channel that brings a tenth of a company is not rounded up to a whole one.
        """
        if not expected:
            return channels, {"spend": None, "discover": None}
        scaled = [
            replace(c, needed=round_up(c.stages[0].volume * self.target / expected))
            for c in channels
        ]
        volumes = {}
        for channel in scaled:
            steps = [(s.name, s.share) for s in channel.stages[1:]]
            chain = _chain(channel.stages[0].name, Decimal(channel.needed), steps)
            volumes[channel.id] = [stage.volume for stage in chain]
        spend = {
            block["id"]: cents(
                volumes[block["id"]][0] * self._value(block, "cost_per_click_eur", scenario, amount)
            )
            for block in self.settings["paid"]
        }
        discover = self.companies_to_find(int(max(volumes["letter"][0], volumes["call"][0])))
        extra = max((discover or 0) - self.researched, 0)
        costs = self.costs(spend, self._drivers(volumes, Decimal(extra)))
        return scaled, {"spend": costs.total(), "discover": discover}

    def forecast(
        self, scenario: str, ad_budget: Decimal | None = None, requests: int | None = None
    ) -> Forecast:
        """What the plan brings. Another ad budget or number of requests changes nothing else."""
        budget = self.ad_budget if ad_budget is None else ad_budget
        channels = [self._paid(block, scenario, budget) for block in self.settings["paid"]]
        channels += self._direct(scenario, requests)
        unique = ONE - self._value(self.settings, "overlap", scenario)
        volumes = {c.id: [stage.volume for stage in c.stages] for c in channels}
        costs = self.costs({c.id: c.ad_spend for c in channels}, self._drivers(volumes, ZERO))
        expected = sum((c.companies for c in channels), ZERO) * unique
        companies = round_down(expected)
        channels, goal = self._for_target(channels, scenario, expected)
        letter = next(c for c in channels if c.id == "letter")
        by_post = required_volumes(self.target, letter.rates)
        spend = goal["spend"]
        possible = sum((c.at_limit for c in channels), ZERO) * unique
        return Forecast(
            scenario=scenario,
            channels=channels,
            expected=expected,
            companies=companies,
            costs=costs,
            cost_per_lead=cost_per_lead(costs.total(), companies),
            unspent_ads=budget - costs.total("ads"),
            target_spend=spend,
            target_cost_per_lead=None if spend is None else cents(spend / self.target),
            companies_to_discover=goal["discover"],
            discover_by_post_alone=self.companies_to_find(by_post[-1]) if by_post else None,
            most_possible=round_down(possible),
            beyond_limits=[
                c.label for c in channels if c.needed and (c.limit is None or c.needed > c.limit)
            ],
        )

    def route(self, scenario: str) -> "Route":
        """The smallest ad budget, in whole euros, that reaches the target within all limits.

        The shares of the ad channels and everything besides ads stay as planned. Without such
        a budget the forecast shows the most that more ad money can buy.
        """
        enough = ZERO  # From here on every funded ad channel is at its limit.
        for block in self.settings["paid"]:
            share = amount(block["budget_share"], "budget_share")
            if share:
                limit = self._paid(block, scenario, ZERO).limit or 0
                price = self._value(block, "cost_per_click_eur", scenario, amount)
                enough = max(enough, limit * price / share)
        low, high = 0, round_up(enough) + 1
        best = self.forecast(scenario, Decimal(high))
        if best.companies < self.target:
            return Route(None, best, best.companies)
        while low < high:
            middle = (low + high) // 2
            if self.forecast(scenario, Decimal(middle)).companies >= self.target:
                high = middle
            else:
                low = middle + 1
        return Route(high, self.forecast(scenario, Decimal(high)), best.companies)

    def by_introductions(self, scenario: str) -> Forecast | None:
        """The target reached with the planned ads and more introduction requests alone.

        Goes beyond the assumed number of requests, so it depends on customers nobody has counted.
        """
        unique = ONE - self._value(self.settings, "overlap", scenario)
        each = prod(self.forecast(scenario).channel("referral").rates) * unique
        if not each:
            return None
        rest = self.forecast(scenario, requests=0).expected
        return self.forecast(scenario, requests=round_up(max(self.target - rest, ZERO) / each))

    def feasibility(self, scenario: str) -> dict:
        """Money and channel capacity answered separately, each with what remains missing."""
        planned, route = self.forecast(scenario), self.route(scenario)
        return {
            "enough_money": planned.companies >= self.target,
            "enough_capacity": route.ad_budget is not None,
            "ad_budget_needed": route.ad_budget,
            # Less than the budget: a full channel cannot spend its share of it.
            "ad_spend_needed": None
            if route.ad_budget is None
            else route.forecast.costs.total("ads"),
            "cash_needed": None
            if route.ad_budget is None
            else route.forecast.costs.total(kind="cash"),
            "spend_needed": None if route.ad_budget is None else route.forecast.costs.total(),
            "most_within_limits": route.most,
            "shortfall_at_budget": max(self.target - planned.companies, 0),
            "shortfall_at_capacity": max(self.target - route.most, 0),
        }

    def broken_by_one_rate(self, scenario: str, ad_budget: Decimal) -> list[tuple[str, str, int]]:
        """Companies left if one value of the scenario stays at its base level, worst first."""
        found = []
        blocks = [*self.settings["paid"], self.settings["referral"], self.settings["outbound"]]
        for block in blocks:
            for key, values in block.items():
                if not isinstance(values, dict) or values.get(scenario) == values.get("base"):
                    continue
                kept = values[scenario]
                values[scenario] = values["base"]
                try:
                    left = self.forecast(scenario, ad_budget).companies
                finally:
                    values[scenario] = kept
                found.append((block["id"], key, left))
        return sorted(found, key=lambda item: item[2])

    def days_for_target(self, forecast: Forecast) -> int | None:
        """Days at this pace. An extrapolation: letters and introductions run out sooner."""
        if not forecast.expected:
            return None
        return round_up(self.target * self.days / forecast.expected)
