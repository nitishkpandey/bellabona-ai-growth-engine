"""Which places the stored research actually covers."""

from .models import Campaign


def same_place(left: str, right: str) -> bool:
    return left.strip().casefold() == right.strip().casefold()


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
