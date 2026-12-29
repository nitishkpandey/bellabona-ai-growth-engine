"""One navigation for every staff page: the same six names in the same order."""

from django import template
from django.urls import reverse
from django.utils import translation

from crm.language import t
from planning.navigation import SECTIONS, Section, overview_url, section_url, sections_for

register = template.Library()
register.simple_tag(overview_url)


def _active(place: str) -> Section | None:
    """The section whose address fits best. "crm/campaign/" is Overview, the rest of crm Leads."""
    if not place:
        return SECTIONS[0]
    fits = [(len(p), s) for s in SECTIONS for p in s.pages if place.startswith(p)]
    return max(fits, key=lambda fit: fit[0])[1] if fits else None


@register.inclusion_tag("planning/worknav.html", takes_context=True)
def worknav(context, switch: str = "", note: str = "") -> dict:
    """Only the sections this person may open. Nothing without a staff login.

    `switch` adds the choice of language on pages without the admin's header: "page" or, while a
    call is running, "in place".
    """
    request = context.get("request")
    user = getattr(request, "user", None)
    if not (user and user.is_active and user.is_staff):
        return {"links": []}
    active = _active(request.path.removeprefix(reverse("admin:index")))
    links = []
    for section in sections_for(user):
        url = section_url(section)
        # "page" is this very page, "true" a page inside the section.
        current = "" if section is not active else "page" if url == request.path else "true"
        with translation.override("de"):
            german = t(section.label)
        names = {"label": t(section.label), "english": section.label, "german": german}
        links.append({**names, "url": url, "current": current})
    return {
        "links": links,
        "switch": switch,
        "note": note,
        "in_place": switch == "in place",
        "request": request,
    }
