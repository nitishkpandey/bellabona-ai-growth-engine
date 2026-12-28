"""Deterministic extraction from German company pages. Page text is data, never instructions.

Every function returns the exact words it relied on. Nothing here is verified: a person has to
confirm a finding in the CRM before it can earn points.
"""

import calendar
import datetime as dt
import json
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from crm.coverage import CITY_NAMES, names_of, same_place
from crm.signals import MOVE, VACANCY, signal_age_limits, why_not_fresh

from .web import base_domain

_TITLES_FILE = Path(__file__).parent / "job_titles.json"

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
        kind = next((k for k, pattern in _PAGE_KINDS if _has(pattern, words)), "")
        if _has(_OFF_TOPIC, unquote(parts.path)):
            continue
        if kind in ("imprint", "terms") or _has(_other_cities(city), words):
            continue
        job = parent == "career" and _has(_JOB, words)
        score = 4 * job + 3 * _has(_city(city), words) + 2 * _has(_BENEFITS, words) + bool(kind)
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
        for sentence in _sentences(text)
    )


# --- facts ---------------------------------------------------------------------------------


_MONTHS: str = "januar februar märz april mai juni juli august september oktober november dezember"
_MONTH = _MONTHS.replace(" ", "|")


def _sentences(text: str) -> list[str]:
    # A full stop before a month name belongs to the date.
    month = "|".join(name.capitalize() for name in _MONTHS.split())
    parts = re.split(rf"\n+|(?<=[.!?])\s+(?!(?:{month})\b)(?=[A-ZÄÖÜ])", text)
    return [part.strip() for part in parts if part.strip()]


def redact(text: str) -> str:
    """Evidence may be copied and exported, so contact details and named speakers are cut."""
    text = re.sub(r"\S+@\S+", "[email removed]", text)
    said = r"sagt|sagte|erklärt|betont|says|said|Herr|Frau|Personalleiter(?:in)?|CEO|Finanzvorstand"
    text = re.sub(rf"\b({_ROLE}|{said})\b(,?:? ){_NAME}", r"\1\2[name removed]", text)
    text = re.sub(
        rf"{_NAME}(?=,? (?:{_ROLE}|CEO|HR|Personal|Leiter|Head of))", "[name removed]", text
    )
    text = re.sub(rf"(, so ){_NAME}", r"\1[name removed]", text)
    return re.sub(r"(?<!\d)(?:\+49|0)[\d /()-]{6,}\d", "[phone removed]", text)


@dataclass(frozen=True)
class StaffClaim:
    value: int
    scope: str  # site, city, group or unspecified, as in crm Evidence
    quote: str


@dataclass(frozen=True)
class StaffRange:
    low: int | None  # None when the source gives only an upper bound.
    high: int
    scope: str
    quote: str

    def __str__(self):
        return f"up to {self.high}" if self.low is None else f"{self.low}-{self.high}"


def _city(city: str, endings: str = "(?:er|s)?") -> str:
    """Any name of the city as a word of its own, by default also with its usual endings."""
    return rf"(?<![^\W\d_])(?:{'|'.join(map(_city_name, names_of(city)))}){endings}(?![^\W\d_])"


def _city_name(name: str) -> str:
    pattern = re.escape(name)
    if name.casefold() in CITY_NAMES["also_a_word"]:  # The capital letter tells them apart.
        pattern = f"(?-i:{re.escape(name[0].upper())}){re.escape(name[1:])}"
    if name.casefold() == "frankfurt":
        pattern += r"(?!\s*(?:\(Oder\)|/\s*Oder|(?:an der )?Oder\b))"
    return pattern


def _other_cities(city: str) -> str:
    others = [_city(name) for name in CITY_NAMES["large_cities"] if not same_place(name, city)]
    return rf"\b(?:{'|'.join(others)})"


_NUMBER = r"\d{1,3}(?:[.,]\d{3})+|\d+"
_STAFF = r"(?:Mitarbeit\w*|employees|colleagues|Beschäftigte\w*|Angestellte\w*|Kolleg(?:inn)?en)\b"
_PEOPLE = r"(?:Personen|Menschen)\b"
_WIDE = (
    r"weltweit|global|international|konzern|gruppe|insgesamt|deutschlandweit|bundesweit|europaweit"
    r"|worldwide|\bcountries\b|\blocations\b"
)
_SITE_WORD = r"\boffice\b|standort|büro|niederlassung|geschäftsstelle|firmensitz|\bwerk\b"
_NOT_CURRENT = (
    r"gegründet|gründung|damals|ehemal|größenklasse|befrag|umfrage|\bsuch(?:en|t)\b|gesucht"
)
_COMPANY_WIDE = r"\bstandorten?\b(?<!standort)|(?:firmen|haupt|unternehmens)?sitz in\b"
_COMPANY_WIDE += r"|headquarter|\bbased in\b"


def _has(pattern: str, text: str) -> bool:
    return bool(re.search(pattern, text, re.I))


_CANTEEN = r"kantine|(?:betriebs|mitarbeiter|firmen|werks|personal)restaurant|\bcanteen\b"
_CANTEEN += r"|betriebsgastronomie"
_FORMER = r"\bfrüher|damals|ehemal|formerly"
_SUBSIDY = r"(?:essens?(?:geld)?|kantinen)zuschu|(?:essens|restaurant)gutschein|mahlzeitenzuschu"
_SUBSIDY += r"|verpflegungszuschu|zuschuss zum (?:mittag)?essen|bezuschuss\w* (?:\w+ ){0,3}\w*essen"
_SUBSIDY += r"|(?:lunch|meal) (?:allowance|voucher|subsid|benefit)"
_FOOD = r"mitarbeiterverpflegung|kostenlose\w* (?:mittagessen|verpflegung)|free lunch"
_FOOD += r"|gemeinsame\w* (?:mittagessen|lunch)"


_ABOUT = r"(?:(?:ca\.|circa|rund|etwa|about) )?"
_RANGE = rf"(?:\b({_NUMBER}) ?(?:-|–|—|bis(?: zu)?|to) ?|\bzwischen ({_NUMBER}) und "
_RANGE += rf"|\bbetween ({_NUMBER}) and |\b(?:bis(?: zu)?|maximal|höchstens|unter|up to"
_RANGE += rf"|(?<!nicht )weniger als|(?:fewer|less) than) ){_ABOUT}({_NUMBER})\b"
_SHARE = rf"(?:\b(?:davon|darunter|of whom|of which)\b|\b(?:{_NUMBER}) of them\b)[^;]*?"


def _whole(number: str) -> int:
    return int(re.sub(r"[.,]", "", number))


def staff_claims(text: str, city: str, today: dt.date | None = None) -> list[StaffClaim]:
    """Single published figures. A range has no single figure, see staff_ranges."""
    return [c for c in _staff(text, city, today) if isinstance(c, StaffClaim)]


def staff_ranges(text: str, city: str, today: dt.date | None = None) -> list[StaffRange]:
    """Published ranges and upper bounds. Neither end is the headcount."""
    return [c for c in _staff(text, city, today) if isinstance(c, StaffRange)]


def _local_share(words: str, scope: str, quote: str) -> list[StaffClaim | StaffRange]:
    """The part of a total that works here. Several numbers are too unclear to choose from."""
    if span := re.search(_RANGE, words, re.I):
        low, high = next((_whole(n) for n in span.groups()[:3] if n), None), _whole(span[4])
        return [StaffRange(low, high, scope, quote)] if low is None or low <= high else []
    numbers = re.findall(rf"\b({_NUMBER})\b", words)
    return [StaffClaim(_whole(numbers[0]), scope, quote)] if len(numbers) == 1 else []


def _staff(text: str, city: str, today: dt.date | None) -> list[StaffClaim | StaffRange]:
    claims, this_year = [], (today or dt.date.today()).year
    for sentence in _sentences(text):
        noun = f"(?:{_STAFF}|{_PEOPLE})" if _has(r"arbeiten|beschäftig", sentence) else _STAFF
        if _has(_NOT_CURRENT, sentence):
            continue
        years = re.findall(
            r"(?<!seit )(?<!since )\b((?:1[5-9]|20)\d\d)\b(?!\+? [A-ZÄÖÜa-zäöü]*\s?"
            rf"{_STAFF})",
            sentence,
            re.I,
        )
        if years and max(map(int, years)) < this_year - 1:
            continue  # A milestone in the company's history.
        wide = _has(_WIDE, sentence) or _has(_COMPANY_WIDE, sentence)
        # A company "from the city" says where the company is from, not where its staff work.
        firm = r"(?:unternehmen|firma|konzern|mittelständler|hersteller|company)"
        wide = wide or _has(rf"(?:{_city(city)})(?:er)? (?:\w+ )?{firm}", sentence)
        here = _has(_city(city), sentence)
        if wide or (here and _has(_other_cities(city), sentence)):
            scope = "group"
        elif not here:
            # Often another branch. Only a statement about the whole company is company-wide.
            scope = "group" if _has(r"\bwir\b", sentence) else "unspecified"
        else:
            scope = "site" if _has(_SITE_WORD, sentence) else "city"
        rest = sentence
        # "840 employees, 774 of them in the city": the total is never local.
        share, shares = None, []
        if here and not _has(_other_cities(city), sentence):
            share = re.search(rf"{_SHARE}(?:{_city(city)})", sentence, re.I)
        if share:
            scope, rest = "group", rest.replace(share[0], " ")
            local = "site" if _has(_SITE_WORD, share[0]) else "city"
            shares = _local_share(share[0], local, sentence)
        for match in re.finditer(rf"{_RANGE} (?:[^\W\d]+ ){{0,2}}{noun}", rest, re.I):
            low, high = next((_whole(n) for n in match.groups()[:3] if n), None), _whole(match[4])
            if low is None or low <= high:  # "2025 – 120 Mitarbeitende" is a year and a number.
                claims.append(StaffRange(low, high, scope, sentence))
            rest = rest.replace(match[0], " ")
        pattern = (
            rf"(?:({_NUMBER}) (?:bzw\.|oder|und) )?\b({_NUMBER})\+? (?:[^\W\d]+ ){{0,2}}{noun}"
        )
        for match in re.finditer(pattern, rest):
            if re.match(r"(?:19|20)\d\d (?:hab|sind|war|wurd|konnt|arbeit)", match[0]):
                continue  # A year followed by a verb, not a headcount.
            for number in filter(None, match.groups()):
                claims.append(StaffClaim(_whole(number), scope, sentence))
        claims += shares
    return claims


def is_minimum(quote: str, value: int) -> bool:
    """Whether the source gives this number only as a lower bound, such as "more than 100"."""
    for match in re.finditer(rf"([^\W\d]+ [^\W\d]+|[^\W\d]+)? ?\b({_NUMBER})(\+?)", quote):
        if int(re.sub(r"[.,]", "", match[2])) == value:
            before = match[1] or ""
            return bool(match[3]) or _has(
                r"\b(über|mehr als|mindestens|ab|over|more than|at least)$", before
            )
    return False


def precision(quote: str, value: int) -> str:
    """How exactly the source gives this number."""
    if is_minimum(quote, value):
        return "at least"
    about = r"rund|knapp|etwa|circa|ca\.|ungefähr|fast|nahezu|almost|about|around|approximately"
    for match in re.finditer(rf"(?:\b(?:{about}) )({_NUMBER})\b", quote, re.I):
        if _whole(match[1]) == value:
            return "about"
    return "as stated"


def canteen(text: str, city: str) -> tuple[str, list[str]]:
    """Return yes, no, unknown or conflict for this city, with the sentences used."""
    word = _CANTEEN
    own = r"\b(unser\w*|eigene\w*|hauseigene\w*|gibt es|verfüg\w*|haben|bieten|keine?)\b"
    answers, quotes = set(), []
    for sentence in _sentences(text):
        if _has(word, sentence) and _has(own, sentence) and _has(_city(city), sentence):
            if _has(_FORMER, sentence) or _has(_SUBSIDY, sentence):
                continue
            if _has(_other_cities(city), sentence):
                continue  # Which of the cities has the canteen is not clear.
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


@dataclass(frozen=True)
class MealNote:
    value: str
    scope: str
    excerpt: str


def meal_notes(text: str, city: str) -> list[MealNote]:
    """Lunch benefits. A subsidy says nothing about a canteen, and neither is a lunch gap."""
    notes = {}
    for sentence in _sentences(text):
        if _has(r"\bkund|\bgäste|customer", sentence) or _has(_FORMER, sentence):
            continue
        if len(sentence) > 400:
            continue
        local = _has(_city(city), sentence)
        if _has(_SUBSIDY, sentence):
            value = "meal subsidy"
        elif _has(_CANTEEN, sentence):
            value = "canteen mentioned" if local else "canteen mentioned, site not stated"
        elif _has(_FOOD, sentence):
            value = "food offered"
        else:
            continue
        notes.setdefault(sentence, MealNote(value, "city" if local else "unspecified", sentence))
    return list(notes.values())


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


_LEAD = r"(?:Manager(?:in)?|Lead|Director|Partner(?:in)?|Leiter(?:in)?|Leitung|Officer)"
_ROLES = rf"(?:(?:Senior |Junior |Global )?(?:HR|People|Human Resources|Talent)[^\n]{{0,30}}{_LEAD}"
_ROLES += r"|(?:Head of|Leiter(?:in)?|Leitung|Director) (?:HR|Human Resources|People|Personal)"
_ROLES += r"|Personal(?:leit|referent|sachbearbeit|entwick)\w+|Recruiter(?:in)?|Finanzvorstand"
_ROLES += r"|(?:Office|Workplace|Facility) Manager(?:in)?|Chief Financial Officer)"
_NOT_A_PERSON = r"unser|\bihre?\b|deine|manag|karriere|human|talent|people|personal|recruit|kontakt"
_NOT_A_PERSON += r"|office|jobs?\b|bewerb|\bhr\b|ansprech|standort"
_NOT_A_PERSON += r"|stellen|vakanz|offene|aktuelle|angebote"


_BUYERS = "(?:" + "|".join(json.loads(_TITLES_FILE.read_text(encoding="utf-8"))["buyers"]) + ")"


# "Einkaufsleiter der Beispiel AG" on a page of references works for somebody else.
_ELSEWHERE = r"\bbei\s+[A-ZÄÖÜ]|\b(?:AG|GmbH|SE|KG|OHG|UG|mbH|eG|Inc|Ltd)\b"


def staff_contact(text: str, company: str = "") -> tuple[str, str] | None:
    """The first published office or HR contact."""
    return next(_contacts(text, _ROLES, company), None)


def staff_contacts(text: str, company: str = "") -> list[tuple[str, str]]:
    """Everybody published with a role that a campaign may write to. The caller picks one."""
    return list(_contacts(text, rf"(?:{_ROLES}|{_BUYERS})", company))


def _contacts(text: str, roles: str, company: str) -> Iterator[tuple[str, str]]:
    pattern = rf"^({_NAME})[ ,|–-]*\n?({roles}\b[^\n]{{0,60}})$"
    for match in re.finditer(pattern, text, re.M):
        name, role = match[1], match[2].strip()
        if _has(_NOT_A_NAME, name) or _has(_NOT_A_PERSON, name) or _has(_VACANCY, role):
            continue
        rest = role.replace(company, "") if company else role
        if _has(r"assist", role) or re.search(_ELSEWHERE, rest):
            continue
        yield name, role


def is_person(name: str) -> bool:
    """Whether a contact is a person with first and last name, not a team or a department."""
    other = _has(_NOT_A_PERSON, name) or _has(r"\bteam\b|abteilung|unbekannt|unknown", name)
    return len(re.findall(r"[^\W\d_]{2,}", name)) >= 2 and not other


def bare_role(role: str) -> str:
    """Only the title, without a name, a number or an address printed behind it."""
    match = re.search(_ROLES, role) or re.search(_BUYERS, role)
    return match[0] if match else ""


# --- signals -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Signal:
    type: str
    scope: str
    excerpt: str
    event_date: dt.date | None = None
    reason: str = ""  # Why it is not current: expired, planned, cancelled, old or undated.
    reported_on: dt.date | None = None  # The article's date. The move was that day or before it.


_JOB = r"office[- ]?manage|büroleit|büroassisten|teamassisten|empfangs|personalreferent"
_JOB += r"|personalleit|personalsachbearbeit|\bHR\b|human resources|recruiter|facility[- ]?manage"
_JOB += r"|workplace[- ]?manage|personalentwick|büromanagement|people (?:and|&|\+) culture"
# "Ausbildung zum ..." is a trainee place; "Personalreferent Ausbildung" is a real HR job.
_NOT_OFFICE_JOB = r"ausbildung zu[mr]?\b|auszubildende\w*\b.{0,12}\bzu[mr]?\b|"
_NOT_OFFICE_JOB += (
    r"^\W*(?:(?:stellenangebot|stellenbezeichnung)\W+)?(?:ausbildung|auszubildend|azubi|intern\b)|"
)
_NOT_OFFICE_JOB += r"praktikum|praktikant|werkstud|\btrainee\b|"
_NOT_OFFICE_JOB += r"berat|consult|\bentwickler|softwareentwick|develop|\bsales\b|vertrieb"
_FILLED = r"bereits (?:\w+ )?besetzt|nicht mehr (?:verfügbar|ausgeschrieben)|no longer available"
_VACANCY = r"\((?:(?:[mwfdx](?:\s*[/|,*]\s*)?){2,4}|all genders)\)"
_AGENCY = r"für (?:unsere[nr]?|eine[nr]?) (?:\w+ )?(?:kunden|mandanten|auftraggeber)|im auftrag"
_AGENCY += r"|arbeitnehmerüberlassung|personalvermittlung"
_PLACE = r"(?:büro|standort|niederlassung|firmensitz|(?:unternehmens)?zentrale|firmengebäude"
_PLACE += r"|büroräume|räumlichkeit|bürogebäude)(?:s|n|en)?\b"
_MOVE = rf"neue[nrsm]?\s(?:\w+\s)?{_PLACE}|\b{_PLACE}\s(?:\w+\s){{0,4}}eröffn"
_MOVE += r"|\bumzug\b|umgezogen"
_SEAT = r"(?:firmen|unternehmens)?(?:standort|sitz)"
_MOVE += rf"|\b(?:wechsel|verlagerung|verlegung) (?:\w+ ){{0,2}}{_SEAT}e?s\b"
_MOVE += rf"|\b{_SEAT}\s(?:\w+\s){{0,8}}verlegt\b"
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


_ENGLISH = {"january": "januar", "february": "februar", "march": "märz", "may": "mai"}
_ENGLISH |= {"june": "juni", "july": "juli", "october": "oktober", "december": "dezember"}
_ANY_DATE = rf"\d{{1,2}}\.?\s?(?:\d{{1,2}}\.|{_MONTH})\s?(?:20)?\d\d\b|20\d\d-\d\d-\d\d"
_DEADLINE = r"(?:bewerbungsfrist|bewerbungsschluss|bewerbungsende|einsendeschluss|closing date"
_DEADLINE += r"|bewerb\w* (?:\w+ ){0,4}bis|(?:application )?deadline|apply (?:by|before|until))"
_CLOSED = r"(?:bewerbungsfrist|ausschreibung|stelle) (?:ist )?(?:bereits )?(?:abgelaufen|beendet)"
_CANCELLED = r"abgesagt|gestoppt|verworfen|storniert|cancell?ed"
_DENIED = r"\bnicht\b(?! nur)|\bkeine?n? (?:umzug|neue)"
_DONE = r"\b(?:wurden?|haben|hat|ist|sind)\b(?:(?!\b(?:wird|werden|soll|sollen|will)\b).)*"
_DONE += (
    r"\b(?:eröffnet|bezogen|umgezogen|eingezogen|verlegt)\b(?!,? (?:wird|werden|soll|sollen)\b)"
)
_DONE += r"|\beröffneten?\b|\b(?:be)?zogen wir\b|\bwir (?:be)?zogen\b"
_DONE += r"|\bmit der (?:\w+ )?(?:eröffnung|einweihung|inbetriebnahme)\b"
_DONE += r"(?:(?!\b(?:wird|werden|soll|sollen|will)\b).)*\b(?:hat|haben|ist|sind)\b"
_PLAN = r"\b(?:wird|werden|soll|sollen|will|wollen|plan\w*|geplant\w*|voraussichtlich|künftig"
_PLAN += r"|demnächst|bald|zukünftig|vorgesehen|verschoben|postponed)\b"


def _expired(advert: str, today: dt.date) -> bool:
    """Only a published deadline before the day of reading. A start date is not a deadline."""
    dates = []
    english = rf"\b({'|'.join(_ENGLISH)})\b"
    advert = re.sub(english, lambda m: _ENGLISH[m[0].lower()], advert, flags=re.I)
    period = rf"({_ANY_DATE})(?:\s?(?:bis|-|–|to)\s?({_ANY_DATE}))?"  # Its last day counts.
    for match in re.finditer(rf"{_DEADLINE}\D{{0,30}}?{period}", advert, re.I):
        written = re.sub(r"\.(\d\d)$", r".20\1", re.sub(r"\s", "", match[2] or match[1]))
        written = re.sub(rf"\.?({_MONTH})", r". \1 ", written, flags=re.I)
        try:
            dates.append(dt.date.fromisoformat(written))
        except ValueError:
            dates.append(_event_date(written))
    dates = [date for date in dates if date]
    return _has(_CLOSED, advert) or bool(dates) and max(dates) < today


def _not_done(sentence: str, today: dt.date) -> str:
    """Whether an opening or move is cancelled or only planned. Empty if it may be current."""
    done = _has(_DONE, sentence)
    if _has(_CANCELLED, sentence) or (_has(_DENIED, sentence) and not done):
        return "cancelled"
    date = _event_date(sentence)
    if date and date > today:
        return "planned"
    later = any(int(year) > today.year for year in re.findall(r"\b(20\d\d)\b", sentence))
    for month, year in re.findall(rf"\b({_MONTH}) (20\d\d)\b", sentence, re.I):
        number = _MONTHS.split().index(month.lower()) + 1
        later = later or (int(year), number) > (today.year, today.month)
    if done and (date or not later):
        return ""
    return "planned" if later or _has(_PLAN, sentence) else ""


_WORKPLACE = r"(?:^|[|•·–—,;(])\W*(?:arbeitsort|einsatzort|dienstort|dienstsitz|arbeitsstätte"
_WORKPLACE += r"|beschäftigungsort|standort|ort|(?:job |work(?:ing)? |office )?location"
_WORKPLACE += r"|place of work)(?: ?\([^)]*\))?"
_TO_BE_FILLED = r"\bam (?:standort|arbeitsort|dienstort) (.{2,60}?) (?:zu besetzen|gesucht)\b"
_FOOTER = r"^\W*(?:impressum|imprint|legal notice|kontakt|contact|datenschutz|copyright|anschrift"
_FOOTER += r"|firmensitz|hauptsitz|sitz der|(?:weitere|ähnliche) (?:jobs|stellen))|^\s*(?:©|\(c\))"


def _workplace(lines: list[str]) -> str:
    """The first explicitly labelled place of work in these lines, or nothing."""
    for number, line in enumerate(lines):
        if match := re.search(rf"{_WORKPLACE}\s*(?::|\s[–-]\s)\s*(\S.*)", line, re.I):
            # Another label or part of the line may follow, such as the company's address.
            return re.split(r"\s*[|;•·]|[.,]?\s+\w+:", match[1])[0]
        if match := re.search(_TO_BE_FILLED, line, re.I):
            return match[1]
        if re.search(rf"^{_WORKPLACE}\W*$", line, re.I) and number + 1 < len(lines):
            return lines[number + 1]
    return ""


def _advert_ends(lines: list[str]) -> dict[int, int]:
    """For each line with a job title, the line where the next advert begins."""
    ends, titles = {}, [n for n, line in enumerate(lines) if _has(_VACANCY, line)]
    stops = [*titles, len(lines)][1:]
    places = [_workplace(lines[n:stop]) for n, stop in zip(titles, stops, strict=True)]
    for at in range(len(titles) - 1, -1, -1):
        end, after = len(lines), at + 1
        if after < len(titles):
            title, other = lines[titles[at]], lines[titles[after]]
            repeated = title in other or other in title
            # A repeated title is the same advert, unless it is offered at another workplace.
            same = repeated and not (places[at] and places[after] and places[at] != places[after])
            end = ends[titles[after]] if same else titles[after]
            places[at] = places[at] or (places[after] if same else "")
        ends[titles[at]] = end
    return ends


def _vacancy_scope(title: str, near: str, workplace: str, city: str) -> str:
    """A labelled workplace decides. Without one, the city must stand in or next to the title."""
    here, elsewhere = _has(_city(city), title), _has(_other_cities(city), title)
    if workplace:
        # "Close to the city" is not in the city.
        place = re.sub(
            rf"\b(?:bei|nahe|nähe|near|\w*raum|\w*region) (?:{_city(city)})",
            "",
            workplace,
            flags=re.I,
        )
        local = _has(_city(city, endings=""), place)  # A street is often named after another town.
        # A work arrangement alone does not contradict the city in the title.
        local = local or (here and workplace.strip().casefold() == "hybrid")
    else:
        local = _has(_city(city), near)
    return "city" if local and (here or not elsewhere) else "unspecified"


def why_not_current(signal_type: str, excerpt: str, today: dt.date) -> str:
    """What the saved words of a signal say against it: expired, planned or cancelled."""
    if signal_type == VACANCY:
        return "expired" if _has(_FILLED, excerpt) or _expired(excerpt, today) else ""
    return _not_done(excerpt, today)


def signals(text: str, city: str, kind: str, today: dt.date) -> list[Signal]:
    """Office or HR vacancies on career pages, and office openings or moves anywhere.

    Nothing in the words speaks against them. `judged_signals` also asks for a date.
    """
    return [s for s in _signals(text, city, kind, today, signal_age_limits({})) if not s.reason]


def past_or_planned(text: str, city: str, kind: str, today: dt.date) -> list[Signal]:
    """Expired vacancies and old, planned or cancelled moves. For review, never a signal."""
    return [s for s in _signals(text, city, kind, today, signal_age_limits({})) if s.reason]


_LONG_AGO = (
    r"\bvor (?:\w+ ){1,3}(?:jahr|monat)|\bdamals|\bseinerzeit|\bseit\b|\bbereits (?:im|in)\b"
)
_LONG_AGO += r"|\b(?:letzt|vergangen|vorig)\w+ jahr|\b(?:anfang|beginn) (?:des|dieses) jahres"
_LONG_AGO += r"|\bfrüh(?:jahr|ling)|\bquartal"
_DAY = rf"\b(\d{{1,2}})\.\s?(?:(\d{{1,2}})\.|({_MONTH})\b)(?:\s?(\d{{4}}))?"


def _last(month: int, published: dt.date) -> dt.date:
    """The last day of a month named without a year, as an article of that day means it."""
    year = published.year - (month > published.month)
    return min(published, dt.date(year, month, calendar.monthrange(year, month)[1]))


def _dated_by_article(signal: Signal, published: dt.date) -> tuple[Signal, dt.date | None]:
    """A completed move without a full date, and the last day on which it can have happened."""
    words = signal.excerpt
    years = {int(year) for year in re.findall(r"\b((?:19|20)\d\d)\b", words)}
    if not _has(_DONE, words) or _has(_LONG_AGO, words) or years - {published.year}:
        return signal, None
    event, latest = None, published
    if match := re.search(_DAY, words, re.I):
        month = int(match[2]) if match[2] else _MONTHS.split().index(match[3].lower()) + 1
        year = int(match[4] or published.year)
        try:
            event = dt.date(year, month, int(match[1]))
            if event > published and not match[4]:
                event = event.replace(year=year - 1)
        except ValueError:
            return signal, None  # No such day, so nobody knows which one was meant.
        latest = event
    elif months := re.findall(rf"\b({_MONTH})\b", words, re.I):
        latest = max(_last(_MONTHS.split().index(m.lower()) + 1, published) for m in months)
    return replace(signal, event_date=event, reported_on=published), latest


def judged_signals(
    text: str,
    city: str,
    kind: str,
    read_on: dt.date,
    limits: dict[str, int],
    published: dt.date | None = None,
) -> list[Signal]:
    """Every signal found, with the reason if it does not count under the campaign's limits.

    `published` is the date of a news article. It dates a completed move that has no day of its
    own, and stays apart from the day of the move. A plan never becomes current through it.
    """
    judged = []
    for s in _signals(text, city, kind, read_on, limits):
        day = s.event_date
        if s.type == MOVE and not s.reason and not s.event_date and published:
            s, day = _dated_by_article(s, published) if published <= read_on else (s, None)
        judged.append(
            s
            if s.reason
            else replace(s, reason=why_not_fresh(s.type, day, read_on, read_on, limits))
        )
    return judged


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
        _has(_STAFFING, s) and _has(_OWN_BUSINESS, s) and not _has(r"\bnicht\b|\bkeine", s)
        for s in _sentences(text)
    )


_POSTED = r"(?:veröffentlicht|ausgeschrieben|online|eingestellt|posted|published)"
_POSTED += r"(?: (?:am|seit|on|since))?\W{0,3}"


def _published(advert: str) -> dt.date | None:
    """The labelled day an advert was published. A start date is not one."""
    match = re.search(rf"\b{_POSTED}({_DATE})", advert, re.I)
    return _event_date(match[1]) if match else None


def _latest_day(sentence: str, heading: str) -> dt.date | None:
    """The last day on which the reported event can have happened, as far as dates are given."""
    for words in (sentence, heading):
        if exact := _event_date(words):
            return exact
        days = []
        for month, year in re.findall(rf"\b({_MONTH}) (20\d\d)\b", words, re.I):
            number = _MONTHS.split().index(month.lower()) + 1
            days.append(dt.date(int(year), number, calendar.monthrange(int(year), number)[1]))
        days = days or [dt.date(int(y), 12, 31) for y in re.findall(r"\b(20\d\d)\b", words)]
        if days:
            return max(days)
    return None


def _signals(
    text: str, city: str, kind: str, today: dt.date, limits: dict[str, int]
) -> list[Signal]:
    results = {}
    lines = text.splitlines()
    if kind == "career":
        ends = _advert_ends(lines)
        first = min(ends, default=0)
        only_job = bool(ends) and ends[first] == len(lines)
        # Some lists print the workplace above each title.
        above = first and _workplace(lines[first - 1 : first])
        above = above and not _workplace(lines[max(ends) :])
        seen = set()
        for index, end in sorted(ends.items()):
            line = lines[index]
            if (line, end) in seen:
                continue  # The title is repeated within its own advert.
            seen.add((line, end))
            if not _has(_JOB, line) or len(line) > 200 or _has(_NOT_OFFICE_JOB, line):
                continue
            advert = lines[index:end]
            footer = next(
                (n for n, other in enumerate(advert) if _has(_FOOTER, other)), len(advert)
            )
            near = " ".join(advert[: min(footer, 3)])
            # A line above belongs to this job unless another job stands before it.
            # A labelled workplace there is judged below, or it is the previous job's.
            before = lines[index - 1] if index else ""
            if not _has(_VACANCY, " ".join(lines[max(0, index - 2) : index])):
                near = near if _workplace([before]) else f"{before} {near}"
            # The end of an advert may be announced anywhere in it, never above the title.
            whole = text if only_job else "\n".join(advert)
            if _has(_AGENCY, near) or _has(_FILLED, whole):
                continue
            place = _workplace([before] if above else advert[:footer])
            if _has(_AGENCY, " ".join(advert[:footer])):
                place = ""  # Probably the workplace at a client.
            scope = _vacancy_scope(line, near, place, city)
            reason = "expired" if _expired(whole, today) else ""
            found = Signal(VACANCY, scope, redact(line), _published(whole), reason)
            results.setdefault((line, end), found)
    heading = ""
    for sentence in _sentences(text):
        if _DATE_LINE.fullmatch(sentence):
            heading = sentence  # In news lists and timelines it dates everything below it.
            continue
        if not (_has(_MOVE, sentence) and _has(_city(city), sentence)) or len(sentence) > 400:
            continue
        year = r"\b((?:19|20)\d\d)\b"
        years = [int(y) for y in re.findall(year, sentence) or re.findall(year, heading)]
        if years and max(years) < today.year - 1:
            continue  # Company history, not a current reason to talk.
        scope = "unspecified" if _has(_other_cities(city), sentence) else "city"
        reason, latest = _not_done(sentence, today), _latest_day(sentence, heading)
        if not reason and latest and (today - latest).days > limits[MOVE]:
            reason = "old"
        found = Signal(MOVE, scope, redact(sentence), _event_date(sentence), reason)
        results.setdefault(sentence, found)
    return list(dict.fromkeys(results.values()))
