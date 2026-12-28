"""Invented results for a demonstration. The same seed always gives the same numbers."""

import random
from datetime import date

from creative.models import CreativeVersion


def simulate_results(
    versions: list[CreativeVersion], source: str, seed: int, start: date, end: date, settings: dict
) -> list[dict]:
    """One row for each ad. How well an ad does is drawn at random, without regard to its story."""
    rules, rows = settings["simulation"], []
    for version in versions:
        dice = random.Random(f"{seed} {version.creative_id}")  # noqa: S311 - invented numbers
        spread = rules["spread_between_ads"]
        impressions = dice.randint(*rules["impressions"])
        rate = rules["click_through_rate"][version.platform] * dice.lognormvariate(0, spread)
        to_lead = rules["click_to_lead_rate"] * dice.lognormvariate(0, spread / 2)
        clicks = sum(dice.random() < min(rate, 1) for _ in range(impressions))
        leads = sum(dice.random() < min(to_lead, 1) for _ in range(clicks))
        qualified = sum(dice.random() < rules["qualified_share"] for _ in range(leads))
        cost = rules["cost_per_click_eur"][version.platform] * dice.uniform(0.85, 1.15)
        rows.append(
            {
                "creative_id": version.creative_id,
                "variant_id": version.variant_id,
                "platform": version.platform,
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "impressions": impressions,
                "clicks": clicks,
                "spend_eur": f"{clicks * cost:.2f}",
                "leads": leads,
                "qualified_leads": qualified,
                "source": source,
                "simulated": "yes",
            }
        )
    return rows
