"""The six sections of the staff pages, for the admin's navigation and for the dashboard."""

from dataclasses import dataclass

from django.conf import settings
from django.urls import reverse


@dataclass(frozen=True)
class Section:
    key: str  # Never shown and never translated.
    label: str
    page: str
    permission: str
    pages: tuple[str, ...]  # What belongs to it, as the start of the address after /admin/.
    dashboard: str = ""  # Its page there, once it has moved.


SECTIONS = (
    Section("overview", "Overview", "index", "", ("campaign/", "crm/campaign/")),
    Section(
        "leads",
        "Leads",
        "crm_campaignrun_changelist",
        "crm.view_campaignrun",
        ("crm/", "discovery/"),
        "dashboard-leads",
    ),
    Section(
        "outreach",
        "Outreach",
        "outreach_draft_changelist",
        "outreach.view_draft",
        ("outreach/",),
        "dashboard-outreach",
    ),
    Section(
        "voice",
        "Voice",
        "outreach_voicecall_changelist",
        "outreach.view_voicecall",
        ("outreach/voicecall/", "outreach/simulatedbooking/"),
        "dashboard-voice",
    ),
    Section(
        "creatives",
        "Creatives",
        "creative_creativeversion_changelist",
        "creative.view_creativeversion",
        ("creative/",),
        "dashboard-creatives",
    ),
    Section(
        "inbound",
        "Inbound",
        "inbound_lead_changelist",
        "inbound.view_lead",
        ("inbound/",),
        "dashboard-inbound",
    ),
)
VOICE = SECTIONS[3]


def is_built() -> bool:
    return (settings.DASHBOARD_DIST / "index.html").is_file()


def overview_url(campaign: int | None = None) -> str:
    """The dashboard, or the admin's own start page while the dashboard is not built."""
    if not is_built():
        return reverse("admin:index")  # It lists every campaign.
    return reverse("dashboard") + (f"?campaign={campaign}" if campaign else "")


def section_url(section: Section) -> str:
    if section is SECTIONS[0]:
        return overview_url()
    if section.dashboard and is_built():
        return reverse(section.dashboard)
    return reverse(f"admin:{section.page}")


def sections_for(user) -> list[Section]:
    """Only the sections this person may open."""
    return [item for item in SECTIONS if not item.permission or user.has_perm(item.permission)]
