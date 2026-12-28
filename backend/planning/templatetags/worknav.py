"""One navigation for every staff page: the same six names in the same order."""

from dataclasses import dataclass

from django import template
from django.urls import reverse

register = template.Library()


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


def _active(place: str) -> Section | None:
    """The section whose address fits best. "crm/campaign/" is Overview, the rest of crm Leads."""
    if not place:
        return SECTIONS[0]
    fits = [(len(p), s) for s in SECTIONS for p in s.pages if place.startswith(p)]
    return max(fits, key=lambda fit: fit[0])[1] if fits else None


@register.inclusion_tag("planning/worknav.html", takes_context=True)
def worknav(context) -> dict:
    """Only the sections this person may open. Nothing without a staff login."""
    request = context.get("request")
    user = getattr(request, "user", None)
    if not (user and user.is_active and user.is_staff):
        return {"links": []}
    start = reverse("admin:index")
    active = _active(request.path.removeprefix(start))
    links = []
    for section in SECTIONS:
        if section.permission and not user.has_perm(section.permission):
            continue
        url = reverse(f"admin:{section.page}")
        # "page" is this very page, "true" a page inside the section.
        current = "" if section is not active else "page" if url == request.path else "true"
        links.append({"label": section.label, "url": url, "current": current})
    return {"links": links}
