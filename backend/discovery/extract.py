"""Deterministic extraction from German company pages. Page text is data, never instructions.

Every function returns the exact words it relied on. Nothing here is verified: a person has to
confirm a finding in the CRM before it can earn points.
"""

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .web import base_domain

# --- pages ---------------------------------------------------------------------------------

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


_AUTOMATION = r"automatisiert\w* (auslesen|abruf|zugriff|abfrage|erfass)|scrap|crawl|robots?\b"
_AUTOMATION += r"|spider|data[- ]mining|\bTDM\b|harvest"
_FORBIDDEN = r"nicht (gestattet|erlaubt|zulässig)|untersag|verboten|unzulässig|vorbehalten"
_FORBIDDEN += r"|prohibited|not (permitted|allowed)|reserved"


def forbids_automation(text: str) -> bool:
    return any(
        re.search(_AUTOMATION, sentence, re.I) and re.search(_FORBIDDEN, sentence, re.I)
        for sentence in _sentences(text)
    )


# --- facts ---------------------------------------------------------------------------------


_MONTHS = "januar februar märz april mai juni juli august september oktober november dezember"
_MONTH = _MONTHS.replace(" ", "|")


def _sentences(text: str) -> list[str]:
    # A full stop before a month name belongs to the date.
    month = "|".join(name.capitalize() for name in _MONTHS.split())
    parts = re.split(rf"\n+|(?<=[.!?])\s+(?!(?:{month})\b)(?=[A-ZÄÖÜ])", text)
    return [part.strip() for part in parts if part.strip()]


def redact(text: str) -> str:
    text = re.sub(r"\S+@\S+", "[email removed]", text)
    return re.sub(r"(?<!\d)(?:\+49|0)[\d /()-]{6,}\d", "[phone removed]", text)


@dataclass(frozen=True)
class StaffClaim:
    value: int
    scope: str  # site, city, group or unspecified, as in crm Evidence
    quote: str


_NUMBER = r"\d{1,3}(?:\.\d{3})+|\d+"
_STAFF = r"(?:Mitarbeit\w*|Beschäftigte\w*|Angestellte\w*|Kolleg(?:inn)?en)\b"
_PEOPLE = r"(?:Personen|Menschen)\b"
_WIDE = (
    r"weltweit|global|international|konzern|gruppe|insgesamt|deutschlandweit|bundesweit|europaweit"
)
_SITE_WORD = r"standort|büro|niederlassung|geschäftsstelle|firmensitz|\bwerk\b"
_NOT_CURRENT = r"gegründet|gründung|damals|ehemal|\bsuch(?:en|t)\b|gesucht"
_COMPANY_WIDE = r"\bstandorten?\b(?<!standort)|(?:firmen|haupt|unternehmens)?sitz in\b"


def _has(pattern: str, text: str) -> bool:
    return bool(re.search(pattern, text, re.I))


def staff_claims(text: str, city: str) -> list[StaffClaim]:
    claims = []
    for sentence in _sentences(text):
        noun = f"(?:{_STAFF}|{_PEOPLE})" if _has(r"arbeiten|beschäftig", sentence) else _STAFF
        if _has(_NOT_CURRENT, sentence):
            continue
        if _has(_WIDE, sentence) or _has(_COMPANY_WIDE, sentence):
            scope = "group"
        elif not _has(re.escape(city), sentence):
            # Often another branch. Only a statement about the whole company is company-wide.
            scope = "group" if _has(r"\bwir\b", sentence) else "unspecified"
        else:
            scope = "site" if _has(_SITE_WORD, sentence) else "city"
        pattern = rf"(?:({_NUMBER}) (?:bzw\.|oder|und) )?\b({_NUMBER}) (?:[^\W\d]+ ){{0,2}}{noun}"
        for match in re.finditer(pattern, sentence):
            if re.match(r"(?:19|20)\d\d (?:hab|sind|war|wurd|konnt|arbeit)", match[0]):
                continue  # A year followed by a verb, not a headcount.
            for number in filter(None, match.groups()):
                claims.append(StaffClaim(int(number.replace(".", "")), scope, sentence))
    return claims


def canteen(text: str, city: str) -> tuple[str, list[str]]:
    """Return yes, no, unknown or conflict for this city, with the sentences used."""
    word = r"kantine|betriebsrestaurant|mitarbeiterrestaurant"
    own = r"\b(unser\w*|eigene\w*|hauseigene\w*|gibt es|verfüg\w*|haben|bieten|keine?)\b"
    answers, quotes = set(), []
    for sentence in _sentences(text):
        if _has(word, sentence) and _has(own, sentence) and _has(re.escape(city), sentence):
            denied = _has(rf"\bkeine?\w? (?:\w+ )?(?:{word})", sentence)
            if _has(r"\bkunden\b", sentence) or (
                not denied and _has(r"\b(?:nicht|keine?\w?)\b", sentence)
            ):
                continue  # Not about its own canteen, or too unclear to decide.
            answers.add("no" if denied else "yes")
            quotes.append(sentence)
    if len(answers) > 1:
        return "conflict", quotes
    return (answers.pop() if answers else "unknown"), quotes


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


_ROLE = r"Geschäftsführ(?:erin|ung|ende[r]?|er)|Vorstandsvorsitzende[r]?|Vorstand|Inhaber(?:in)?"
_ROLE = rf"(?:{_ROLE}|Vertreten durch)"
_TITLE = r"(?:(?:Prof|Dr|Dipl)\.[-\w.]* )*"
_WORD = r"[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?"
_NAME = rf"{_TITLE}{_WORD}(?: [A-Z]\.)?(?: {_WORD}){{1,2}}\b"
_NOT_A_NAME = r"gmbh|\bag\b|\bkg\b|verwaltung|telefon|register|straße|gesellschaft|vertret|handels"
_NOT_A_NAME += r"|umsatz|amtsgericht|sitz|geschäft|vorstand|inhaber|kontakt|haftung|die |den |der "
_NOT_A_NAME += r"|\bunser|\bteam\b|leistung|\büber\b|karriere|datenschutz|startseite"


def executive(text: str) -> tuple[str, str] | None:
    """A publicly named manager from a legal notice. Says nothing about buying authority."""
    for match in re.finditer(rf"({_ROLE})\b[^\S\n]*:?\s*({_NAME})([^\n]*)", text):
        role, name, rest = match.groups()
        if _has(r"^\s*(gmbh|ag\b|kg\b)", rest):
            continue
        # A third word may be a surname or the next label, such as a telephone number.
        shorter = name.rsplit(" ", 1)[0]
        for option in (name, shorter):
            if re.fullmatch(_NAME, option) and not _has(_NOT_A_NAME, option):
                return option, role
    return None


# --- signals -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Signal:
    type: str
    scope: str
    excerpt: str
    event_date: dt.date | None = None


_JOB = r"office[- ]?manage|büroleit|büroassisten|teamassisten|empfangs|personalreferent"
_JOB += r"|personalleit|personalsachbearbeit|\bHR\b|human resources|recruiter|facility[- ]?manage"
_VACANCY = r"\((?:[mwfdx](?:\s*[/|,*]\s*)?){2,4}\)"
_AGENCY = r"für (?:unsere[nr]?|eine[nr]?) (?:\w+ )?(?:kunden|mandanten|auftraggeber)|im auftrag"
_AGENCY += r"|arbeitnehmerüberlassung|personalvermittlung"
_PLACE = r"(?:büro|standort|niederlassung|firmensitz|(?:unternehmens)?zentrale|firmengebäude"
_PLACE += r"|büroräume|bürogebäude)(?:s|n|en)?\b"
_MOVE = rf"neue[nrsm]?\s(?:\w+\s)?{_PLACE}|\b{_PLACE}\s(?:\w+\s){{0,4}}eröffn"
_MOVE += r"|\bumzug\b|umgezogen"
_DATE = rf"\d{{1,2}}\.\s?(?:\d{{1,2}}\.|{_MONTH})\s?\d{{4}}"
_DATE_LINE = re.compile(rf"(?:{_DATE}|(?:19|20)\d\d(?:\s?[-–—]\s?(?:19|20)\d\d)?)", re.I)


def _event_date(sentence: str) -> dt.date | None:
    """Only a complete published date counts. A missing day is never filled in."""
    if match := re.search(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?(20\d\d)\b", sentence):
        day, month, year = map(int, match.groups())
    elif match := re.search(rf"\b(\d{{1,2}})\. ({_MONTH}) (20\d\d)", sentence, re.I):
        day, year = int(match[1]), int(match[3])
        month = _MONTHS.split().index(match[2].lower()) + 1
    else:
        return None
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def signals(text: str, city: str, kind: str, today: dt.date) -> list[Signal]:
    """Office or HR vacancies on career pages, and office openings or moves anywhere."""
    results = {}
    lines = text.splitlines()
    if kind == "career":
        for index, line in enumerate(lines):
            title = _has(_JOB, line) and _has(_VACANCY, line) and len(line) <= 200
            after = lines[index + 1 : index + 3]
            nxt = next((i for i, other in enumerate(after) if _has(_VACANCY, other)), len(after))
            near = " ".join([line, *after[:nxt]])  # Stop where the next job begins.
            if title and not _has(_AGENCY, near):
                scope = "city" if _has(re.escape(city), near) else "unspecified"
                results.setdefault(line, Signal("office_or_hr_vacancy", scope, redact(line)))
    heading = ""
    for sentence in _sentences(text):
        if _DATE_LINE.fullmatch(sentence):
            heading = sentence  # In news lists and timelines it dates everything below it.
            continue
        if not (_has(_MOVE, sentence) and _has(re.escape(city), sentence)) or len(sentence) > 400:
            continue
        year = r"\b((?:19|20)\d\d)\b"
        years = [int(y) for y in re.findall(year, sentence) or re.findall(year, heading)]
        if years and max(years) < today.year - 1:
            continue  # Company history, not a current reason to talk.
        found = Signal("office_opening_or_move", "city", redact(sentence), _event_date(sentence))
        results.setdefault(sentence, found)
    return list(results.values())
