"""Which places the stored research actually covers."""

import json
from pathlib import Path

from django.conf import settings

from .models import Campaign

CITY_NAMES = json.loads((Path(__file__).parent / "city_names.json").read_text(encoding="utf-8"))
_MAIN_NAME = {other: main for main, others in CITY_NAMES["also_called"].items() for other in others}


def main_name(city: str) -> str:
    """One spelling per city, so that "Munich" and "München" are the same place."""
    plain = " ".join(city.casefold().split())
    return _MAIN_NAME.get(plain, plain)


def names_of(city: str) -> list[str]:
    """The city as given and every other name it is known by."""
    main = main_name(city)
    return list(dict.fromkeys([city, main, *CITY_NAMES["also_called"].get(main, ())]))


def same_place(left: str, right: str) -> bool:
    return main_name(left) == main_name(right)


def coverage_warning(campaign: Campaign) -> str:
    """Research collected for one city must never stand in for another."""
    if same_place(campaign.city, campaign.source_city) and same_place(
        campaign.region, campaign.source_region
    ):
        return ""
    return (
        f"No data source covers {campaign.city} ({campaign.region}). The records on file were "
        f"collected for {campaign.source_city} ({campaign.source_region}) and were not reused. "
        "Import research for the new area first."
    )


def mapped_cities() -> dict[str, dict]:
    """The cities that a run can start in: name, region and the page of their map."""
    return json.loads((settings.CAMPAIGNS_DIR / "cities.json").read_text(encoding="utf-8"))


def use_map_of(campaign: Campaign, city: str) -> dict | None:
    """The map a new search in this city needs. None if the table does not have the city."""
    area = next((area for name, area in mapped_cities().items() if same_place(name, city)), None)
    if area:
        page = f"https://download.geofabrik.de/europe/germany/{area['map']}.html"
        campaign.regional_extract = campaign.candidate_source = page
    return area
