"""Reads German company pages. Page text is data, never instructions.

What the words mean is decided in engines/lead_engine. Every function there returns the exact
words it relied on. Nothing is verified: a person has to confirm a finding in the CRM before it
can earn points.
"""

import datetime as dt
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from engines.lead_engine.canteen import canteen
from engines.lead_engine.german_text import city_pattern, has, other_cities, sentences
from engines.lead_engine.headcount import staff_claims
from engines.lead_engine.signals import OFFICE_JOB
from integrations.scraping.web import base_domain

_BLOCKS = {"p", "div", "li", "br", "tr", "td", "h1", "h2", "h3", "h4", "h5", "h6", "section"}
_BLOCKS |= {"article", "header", "footer", "ul", "ol", "table", "address", "dt", "dd", "title"}
_HIDDEN = {"script", "style", "noscript", "template", "svg"}
_PAGE_KINDS = (
    ("imprint", r"impressum|imprint"),
    ("terms", r"nutzungsbedingungen|terms"),
    ("career", r"karriere|career|jobs?\b|stellenangebot|stellenanzeige"),
    ("news", r"aktuelles|\bnews\b|presse|neuigkeiten"),
    ("location", r"standort|locations?\b|niederlassung"),
    ("about", r"(ü|ue)ber[-_ ]?uns|about|unternehmen\b"),
)


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links, self._hidden, self._href, self._label = [], [], 0, None, []

    def handle_starttag(self, tag, attrs):
        if tag in _HIDDEN:
            self._hidden += 1
        elif tag in _BLOCKS:
            self.parts.append("\n")
        if tag == "a":
            self._href, self._label = dict(attrs).get("href"), []

    def handle_endtag(self, tag):
        if tag in _HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag in _BLOCKS:
            self.parts.append("\n")
        if tag == "a" and self._href:
            self.links.append((self._href, " ".join(self._label)))
            self._href = None

    def handle_data(self, data):
        if not self._hidden:
            self.parts.append(re.sub(r"\s+", " ", data))
            self._label.append(data)


def _parse(html: str) -> _Page:
    page = _Page()
    page.feed(html)
    page.close()
    return page


def page_text(html: str) -> str:
    raw = "".join(_parse(html).parts)
    raw = "".join(c for c in raw if unicodedata.category(c) != "Cf")  # Soft hyphens and the like.
    lines = (re.sub(r"\s+", " ", line).strip() for line in raw.split("\n"))
    return "\n".join(line for line in lines if line)


def links(html: str, url: str) -> dict[str, str]:
    """The first link of each useful kind that stays on the company's own domain."""
    chosen: dict[str, str] = {}
    for href, label in _parse(html).links:
        try:
            target = urljoin(url, href.strip()).split("#")[0]
            own = urlsplit(target).scheme in ("http", "https")
            own = own and base_domain(target) == base_domain(url)
        except ValueError:
            continue
        if not own:
            continue
        for kind, pattern in _PAGE_KINDS:
            if re.search(pattern, f"{label} {urlsplit(target).path}", re.I):
                chosen.setdefault(kind, target)
                break
    return chosen


_FILES = re.compile(r"\.(?:pdf|jpe?g|png|zip|docx?|xlsx?|mp4)$", re.I)
_OFF_TOPIC = r"^/(?:fr|es|it|nl|pl|pt|cs|cz|ja|zh|ru|tr|sv|da|fi|hu)(?:[-/]|$)|/blog\b"
_OFF_TOPIC += r"|referenz|success|case-stud|agentur|datenschutz|privacy|login"
_BENEFITS = r"benefit|vorteile|kantine|verpflegung|essenszuschu|arbeiten bei|working at"


def deep_links(html: str, url: str, city: str, parent: str) -> list[tuple[int, str, str]]:
    """Further pages worth reading, best first: local jobs, the city's page, benefits, news."""
    ranked: dict[str, tuple[int, str, str]] = {}
    for href, label in _parse(html).links:
        try:
            target = urljoin(url, href.strip()).split("#")[0]
            parts = urlsplit(target)
            own = parts.scheme in ("http", "https") and base_domain(target) == base_domain(url)
        except ValueError:
            continue
        if not own or _FILES.search(parts.path) or target == url:
            continue
        words = f"{label} {unquote(parts.path)}"
        kind = next((k for k, pattern in _PAGE_KINDS if has(pattern, words)), "")
        if has(_OFF_TOPIC, unquote(parts.path)):
            continue
        if kind in ("imprint", "terms") or has(other_cities(city), words):
            continue
        job = parent == "career" and has(OFFICE_JOB, words)
        score = (
            4 * job + 3 * has(city_pattern(city), words) + 2 * has(_BENEFITS, words) + bool(kind)
        )
        if score:
            known = ranked.get(target, (0,))
            if score > known[0]:
                ranked[target] = (score, "career" if job else kind or parent, target)
    return sorted(ranked.values(), key=lambda row: -row[0])


def published_on(html: str) -> dt.date | None:
    """The day an article says it was published, for machines. Several days are a list of news."""
    tags = re.findall(r"<meta\b[^>]*\barticle:published_time\b[^>]*>", html, re.I)
    dates = [re.search(r"\bcontent=[\"'](\d{4}-\d\d-\d\d)", tag, re.I) for tag in tags]
    found = {match[1] for match in dates if match}
    found = found or set(re.findall(r'"datePublished"\s*:\s*"(\d{4}-\d\d-\d\d)', html))
    try:
        return dt.date.fromisoformat(found.pop()) if len(found) == 1 else None
    except ValueError:
        return None


_AUTOMATION = r"automatisiert\w* (auslesen|abruf|zugriff|abfrage|erfass)|scrap|crawl|robots?\b"
_AUTOMATION += r"|spider|data[- ]mining|\bTDM\b|harvest"
_FORBIDDEN = r"nicht (gestattet|erlaubt|zulässig)|untersag|verboten|unzulässig|vorbehalten"
_FORBIDDEN += r"|prohibited|not (permitted|allowed)|reserved"


def forbids_automation(text: str) -> bool:
    return any(
        re.search(_AUTOMATION, sentence, re.I) and re.search(_FORBIDDEN, sentence, re.I)
        for sentence in sentences(text)
    )


def site_facts(text: str, city: str) -> dict:
    """Summary for one text. A company-wide number never becomes a local one."""
    local = [c for c in staff_claims(text, city) if c.scope in ("site", "city")]
    values = {c.value for c in local}
    status, canteen_quotes = canteen(text, city)
    return {
        "site_staff": values.pop() if len(values) == 1 else None,
        "staff_conflict": len({c.value for c in local}) > 1,
        "canteen": status,
        "quotes": [*dict.fromkeys(c.quote for c in local), *canteen_quotes],
    }


_STAFFING = r"arbeitnehmerüberlassung|personalvermittlung|zeitarbeit|personaldienstleist"
_OWN_BUSINESS = (
    r"spezialisiert auf|(?:ihr|als) (?:\w+ )?(?:partner|spezialist|dienstleister)\w* (?:für|in)"
)
_OWN_BUSINESS += (
    r"|(?:wir|unternehmen) (?:sind|ist) (?:\w+ ){0,3}(?:zeitarbeit|personaldienstleist)"
)


def is_staffing_firm(text: str) -> bool:
    """Whether the firm says that placing staff with others is its own business."""
    return any(
        has(_STAFFING, s) and has(_OWN_BUSINESS, s) and not has(r"\bnicht\b|\bkeine", s)
        for s in sentences(text)
    )
