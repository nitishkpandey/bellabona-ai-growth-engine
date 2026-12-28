"""The six sections of the staff pages, for the admin's navigation and for the dashboard."""

from dataclasses import dataclass

from django.conf import settings
from django.urls import reverse


@dataclass(frozen=True)
class Section:
    label: str
    page: str
    permission: str
    pages: tuple[str, ...]  # What belongs to it, as the start of the address after /admin/.


SECTIONS = (
    Section("Overview", "index", "", ("campaign/", "crm/campaign/")),
    Section("Leads", "crm_campaignrun_changelist", "crm.view_campaignrun", ("crm/", "discovery/")),
    Section("Outreach", "outreach_draft_changelist", "outreach.view_draft", ("outreach/",)),
    Section(
        "Voice",
        "outreach_voicecall_changelist",
        "outreach.view_voicecall",
        ("outreach/voicecall/", "outreach/simulatedbooking/"),
    ),
    Section(
        "Creatives",
        "creative_creativeversion_changelist",
        "creative.view_creativeversion",
        ("creative/",),
    ),
    Section("Inbound", "inbound_lead_changelist", "inbound.view_lead", ("inbound/",)),
)


def overview_url(campaign: int | None = None) -> str:
    """The dashboard, or the admin's own start page while the dashboard is not built."""
    if not (settings.DASHBOARD_DIST / "index.html").is_file():
        return reverse("admin:index")  # It lists every campaign.
    return reverse("dashboard") + (f"?campaign={campaign}" if campaign else "")


def section_url(section: Section) -> str:
    return overview_url() if section is SECTIONS[0] else reverse(f"admin:{section.page}")


def sections_for(user) -> list[Section]:
    """Only the sections this person may open."""
    return [item for item in SECTIONS if not item.permission or user.has_perm(item.permission)]
