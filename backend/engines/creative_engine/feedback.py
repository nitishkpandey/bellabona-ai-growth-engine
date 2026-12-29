"""Rates, costs, comparisons and recommendations. Plain arithmetic, no database and no model."""

import json
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import NormalDist

CONTINUE = "Continue testing"
INSUFFICIENT = "Insufficient evidence"
PROMISING = "Promising"
UNDERPERFORMING = "Underperforming"
COUNTS = ("impressions", "clicks", "spend_cents", "leads", "qualified_leads")
# Shares of a total can be compared with a test. What is counted, out of what.
SHARES = {
    "click_through_rate": ("clicks", "impressions"),
    "click_to_lead_rate": ("leads", "clicks"),
}
COSTS = {
    "cost_per_click": "clicks",
    "cost_per_lead": "leads",
    "cost_per_qualified_lead": "qualified_leads",
}


class SettingsProblem(Exception):
    """The experiment settings cannot be used."""


@dataclass(frozen=True)
class Performance:
    """The totals of one ad in one data source."""

    creative_id: str
    variant_id: str
    story: str
    persona: str
    format: str
    platform: str
    periods: tuple[tuple[str, str], ...]
    impressions: int
    clicks: int | None = None
    spend_cents: int | None = None
    leads: int | None = None
    qualified_leads: int | None = None
    parent: str = ""
    changed: str = ""
    language: str = "de"
    origin: str = ""  # The first ad, if this one only shows it with a new price or button.


def load_settings(path: Path = Path(__file__).parent / "feedback_settings.json") -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    plan = data["next_batch"]
    shares = [data["primary_metric"], *plan["change_for_weak_metric"]]
    valid = (
        set(shares) <= set(SHARES)
        and data["cost_metric"] in COSTS
        and set(data["groups"]["same"]) <= {"platform", "persona", "format", "language", "story"}
        and {"platform", "persona", "format", "language"} <= set(data["groups"]["same"])
        and set(data["minimum"]) <= set(COUNTS)
        and all(type(value) is int and value > 0 for value in data["minimum"].values())
        and set(plan["parents"]) <= {CONTINUE, PROMISING}
        and 0 < data["significance_level"] <= 0.1
        and data["smallest_relevant_difference"] >= 0
        and data["highest_cost_ratio"] >= 1
        and min(plan["variants"], plan["per_story"]) >= 1
    )
    if not valid:
        raise SettingsProblem(f"{path.name} holds unknown names or impossible limits.")
    return data


def divide(top: float | None, bottom: float | None) -> float | None:
    """None when a value is missing or there is nothing to divide by."""
    return None if top is None or not bottom else top / bottom


def calculate_metrics(counts: dict) -> dict[str, float | None]:
    """Shares as fractions, costs in euros."""
    shares = {name: divide(counts[a], counts[b]) for name, (a, b) in SHARES.items()}
    spend = None if counts["spend_cents"] is None else counts["spend_cents"] / 100
    return {**shares, **{name: divide(spend, counts[per]) for name, per in COSTS.items()}}


def add_up(ads: list[Performance]) -> dict:
    """Totals of several ads. One missing value makes the total unknown."""
    values = {name: [getattr(ad, name) for ad in ads] for name in COUNTS}
    return {name: None if None in found else sum(found) for name, found in values.items()}


def probability_of_chance(hits: int, total: int, other_hits: int, other_total: int) -> float:
    """Two-sided test of two shares. A small value means chance alone is an unlikely reason."""
    share = divide(hits + other_hits, total + other_total) or 0.0
    # The test needs about five expected cases on every side. Below that it shows false certainty.
    if min(total, other_total) * min(share, 1 - share) < 5:
        return 1.0
    spread = math.sqrt(share * (1 - share) * (1 / total + 1 / other_total))
    return math.erfc(abs(hits / total - other_hits / other_total) / spread / math.sqrt(2))


def group_ads(ads: list[Performance], settings: dict) -> dict[tuple, list[Performance]]:
    groups = defaultdict(list)
    for ad in sorted(ads, key=lambda ad: ad.creative_id):
        key = tuple(getattr(ad, name) for name in settings["groups"]["same"])
        groups[(*key, ad.periods)].append(ad)
    return dict(groups)


def lacking(ad: Performance, settings: dict) -> list[str]:
    """Which counts are missing or below the minimum. A rate always needs something to divide by."""
    _, base = SHARES[settings["primary_metric"]]
    found = []
    for name in ("clicks", "spend_cents", "leads", "qualified_leads"):
        if getattr(ad, name) is None:
            found.append(f"{name.replace('_', ' ')} not reported")
    for name, least in {base: 1, **settings["minimum"]}.items():
        value = getattr(ad, name)
        if value is not None and value < least:
            found.append(f"{value} {name.replace('_', ' ')}, at least {least} needed")
    return found


def _compare(ad: Performance, group: list[Performance], settings: dict) -> dict | None:
    """Against its own parent if that is in the group, otherwise against the other ads."""
    parents = [other for other in group if other.creative_id == ad.parent]
    others = parents or [other for other in group if other is not ad and other.parent == ""]
    # The same idea at an old and a new price is not a pair of different ideas.
    others = [o for o in others if (o.origin or o.creative_id) != (ad.origin or ad.creative_id)]
    others = [other for other in others if not lacking(other, settings)]
    if not others:
        return None
    count, base = SHARES[settings["primary_metric"]]
    totals = add_up(others)
    own, rest = divide(getattr(ad, count), getattr(ad, base)), divide(totals[count], totals[base])
    return {
        "kind": f"only the {ad.changed} differs" if parents else "different ideas",
        "against": [other.creative_id for other in others],
        "metrics": calculate_metrics(totals),
        "difference": None if own is None or not rest else own / rest - 1,
        "chance": probability_of_chance(
            getattr(ad, count), getattr(ad, base), totals[count], totals[base]
        ),
    }


def _judge(own: dict, compared: dict | None, settings: dict) -> tuple[str, str]:
    metric = settings["primary_metric"].replace("_", " ")
    cost_name = settings["cost_metric"].replace("_", " ")
    if compared is None:
        return CONTINUE, "No other ad in the same group has enough data to compare with."
    difference, level = compared["difference"], settings["significance_level"]
    if difference is None:
        return CONTINUE, f"The {metric} of the group is zero, so there is no fair comparison."
    seen = f"The {metric} is {abs(difference):.0%} {'above' if difference >= 0 else 'below'} the "
    seen += f"comparison (adjusted p = {compared['adjusted']:.3f})"
    if compared["adjusted"] >= level:
        return CONTINUE, f"{seen}. That can be chance."
    if abs(difference) < settings["smallest_relevant_difference"]:
        return CONTINUE, f"{seen}. That is too small to matter."
    ratio = divide(own[settings["cost_metric"]], compared["metrics"][settings["cost_metric"]])
    if ratio is None:
        return CONTINUE, f"{seen}, but the {cost_name} is unknown."
    limit = settings["highest_cost_ratio"]
    if difference > 0 and ratio > limit:
        return CONTINUE, f"{seen}, but the {cost_name} is {ratio:.2f} times as high."
    if difference < 0 and ratio < 1 / limit:
        return CONTINUE, f"{seen}, but the {cost_name} is only {ratio:.2f} times as high."
    note = f"{seen}. The {cost_name} is {ratio:.2f} times that of the comparison."
    return (PROMISING if difference > 0 else UNDERPERFORMING), note


def recommend(ads: list[Performance], settings: dict) -> list[dict]:
    """One explained recommendation for every ad."""
    rows = []
    for key, group in group_ads(ads, settings).items():
        for ad in group:
            short = lacking(ad, settings)
            rows.append(
                {
                    "ad": ad,
                    "group": ", ".join(key[:-1]),
                    "metrics": calculate_metrics(vars(ad)),
                    "lacking": short,
                    "comparison": None if short else _compare(ad, group, settings),
                }
            )
    # Many comparisons find something by chance, so each one has to be clearer (Bonferroni).
    tests = sum(row["comparison"] is not None for row in rows)
    for row in rows:
        if compared := row["comparison"]:
            compared["adjusted"] = min(compared["chance"] * tests, 1.0)
        if row["lacking"]:
            row["recommendation"], row["reason"] = INSUFFICIENT, "; ".join(row["lacking"]) + "."
        else:
            row["recommendation"], row["reason"] = _judge(row["metrics"], compared, settings)
    return rows


def needed_sample(rate: float | None, lift: float, level: float) -> int | None:
    """Rough size of each side to find this lift in four of five tests. The rate is a share."""
    if not rate or not lift or rate * (1 + lift) >= 1:
        return None
    normal, better = NormalDist(), rate * (1 + lift)
    reach = normal.inv_cdf(1 - level / 2) + normal.inv_cdf(0.8)
    return math.ceil(reach**2 * (rate * (1 - rate) + better * (1 - better)) / (better - rate) ** 2)
