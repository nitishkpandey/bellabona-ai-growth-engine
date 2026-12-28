"""Published staff numbers and where they apply. A company-wide number is never a local one."""

import datetime as dt
import re
from dataclasses import dataclass

from .german_text import NUMBER, city_pattern, has, other_cities, sentences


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


_ABOUT = r"(?:(?:ca\.|circa|rund|etwa|about) )?"
_RANGE = rf"(?:\b({NUMBER}) ?(?:-|–|—|bis(?: zu)?|to) ?|\bzwischen ({NUMBER}) und "
_RANGE += rf"|\bbetween ({NUMBER}) and |\b(?:bis(?: zu)?|maximal|höchstens|unter|up to"
_RANGE += rf"|(?<!nicht )weniger als|(?:fewer|less) than) ){_ABOUT}({NUMBER})\b"
_SHARE = rf"(?:\b(?:davon|darunter|of whom|of which)\b|\b(?:{NUMBER}) of them\b)[^;]*?"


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
    numbers = re.findall(rf"\b({NUMBER})\b", words)
    return [StaffClaim(_whole(numbers[0]), scope, quote)] if len(numbers) == 1 else []


def _staff(text: str, city: str, today: dt.date | None) -> list[StaffClaim | StaffRange]:
    claims, this_year = [], (today or dt.date.today()).year
    for sentence in sentences(text):
        noun = f"(?:{_STAFF}|{_PEOPLE})" if has(r"arbeiten|beschäftig", sentence) else _STAFF
        if has(_NOT_CURRENT, sentence):
            continue
        years = re.findall(
            r"(?<!seit )(?<!since )\b((?:1[5-9]|20)\d\d)\b(?!\+? [A-ZÄÖÜa-zäöü]*\s?"
            rf"{_STAFF})",
            sentence,
            re.I,
        )
        if years and max(map(int, years)) < this_year - 1:
            continue  # A milestone in the company's history.
        wide = has(_WIDE, sentence) or has(_COMPANY_WIDE, sentence)
        # A company "from the city" says where the company is from, not where its staff work.
        firm = r"(?:unternehmen|firma|konzern|mittelständler|hersteller|company)"
        wide = wide or has(rf"(?:{city_pattern(city)})(?:er)? (?:\w+ )?{firm}", sentence)
        here = has(city_pattern(city), sentence)
        if wide or (here and has(other_cities(city), sentence)):
            scope = "group"
        elif not here:
            # Often another branch. Only a statement about the whole company is company-wide.
            scope = "group" if has(r"\bwir\b", sentence) else "unspecified"
        else:
            scope = "site" if has(_SITE_WORD, sentence) else "city"
        rest = sentence
        # "840 employees, 774 of them in the city": the total is never local.
        share, shares = None, []
        if here and not has(other_cities(city), sentence):
            share = re.search(rf"{_SHARE}(?:{city_pattern(city)})", sentence, re.I)
        if share:
            scope, rest = "group", rest.replace(share[0], " ")
            local = "site" if has(_SITE_WORD, share[0]) else "city"
            shares = _local_share(share[0], local, sentence)
        for match in re.finditer(rf"{_RANGE} (?:[^\W\d]+ ){{0,2}}{noun}", rest, re.I):
            low, high = next((_whole(n) for n in match.groups()[:3] if n), None), _whole(match[4])
            if low is None or low <= high:  # "2025 – 120 Mitarbeitende" is a year and a number.
                claims.append(StaffRange(low, high, scope, sentence))
            rest = rest.replace(match[0], " ")
        pattern = rf"(?:({NUMBER}) (?:bzw\.|oder|und) )?\b({NUMBER})\+? (?:[^\W\d]+ ){{0,2}}{noun}"
        for match in re.finditer(pattern, rest):
            if re.match(r"(?:19|20)\d\d (?:hab|sind|war|wurd|konnt|arbeit)", match[0]):
                continue  # A year followed by a verb, not a headcount.
            for number in filter(None, match.groups()):
                claims.append(StaffClaim(_whole(number), scope, sentence))
        claims += shares
    return claims


def is_minimum(quote: str, value: int) -> bool:
    """Whether the source gives this number only as a lower bound, such as "more than 100"."""
    for match in re.finditer(rf"([^\W\d]+ [^\W\d]+|[^\W\d]+)? ?\b({NUMBER})(\+?)", quote):
        if int(re.sub(r"[.,]", "", match[2])) == value:
            before = match[1] or ""
            return bool(match[3]) or has(
                r"\b(über|mehr als|mindestens|ab|over|more than|at least)$", before
            )
    return False


def precision(quote: str, value: int) -> str:
    """How exactly the source gives this number."""
    if is_minimum(quote, value):
        return "at least"
    about = r"rund|knapp|etwa|circa|ca\.|ungefähr|fast|nahezu|almost|about|around|approximately"
    for match in re.finditer(rf"(?:\b(?:{about}) )({NUMBER})\b", quote, re.I):
        if _whole(match[1]) == value:
            return "about"
    return "as stated"
