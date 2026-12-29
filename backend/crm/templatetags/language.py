"""{% load language %} for templates of both sites: texts, numbers of a page, and the switch."""

from pathlib import Path

from django import template
from django.http import QueryDict
from django.utils.html import format_html
from django.utils.safestring import SafeData, mark_safe

from crm.language import LANGUAGES, NAME, current, euros, t

register = template.Library()
register.simple_tag(t)
register.filter(euros)


@register.filter("t")
def translated(text) -> SafeData | str:
    """Finished HTML, such as the admin's own messages, is in the right language already."""
    return text if isinstance(text, SafeData) else t(str(text))


register.simple_tag(current, name="page_language")

SCRIPT = (Path(__file__).parents[1] / "language_switch.js").read_text(encoding="utf-8")


@register.simple_tag(takes_context=True)
def language_switch(context, query: str = "", other_query: str = "", in_place: bool = False) -> str:
    """English | Deutsch. `other_query` is for a page whose address depends on the language.

    `in_place` only changes the navigation. A page with a running call must not be loaded again.
    """
    request = context["request"]
    links = []
    for code, name in zip(LANGUAGES, ("English", "Deutsch"), strict=True):
        given = query if code == current() else other_query
        address = QueryDict(given, mutable=True) if given else request.GET.copy()
        address[NAME] = code
        here = mark_safe(' aria-current="true"') if code == current() else ""
        links.append(
            format_html(
                '<a href="?{}" lang="{}" hreflang="{}" data-language="{}"{}>{}</a>',
                *(address.urlencode(), code, code, code, here, name),
            )
        )
    nonce = getattr(request, "csp_nonce", "")
    return format_html(
        '<div class="language" role="group" aria-label="{}"{}>{} {}</div>'
        '<script nonce="{}">{}</script>',
        t("Language"),
        mark_safe(" data-in-place") if in_place else "",
        *links,
        nonce,
        mark_safe(SCRIPT),  # noqa: S308  Our own file, with nothing of a visitor in it.
    )
