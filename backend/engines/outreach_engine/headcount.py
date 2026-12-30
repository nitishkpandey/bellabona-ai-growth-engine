"""Tell people on site from other numbers. The same for every language."""

import re
from dataclasses import dataclass

_YEAR = re.compile(r"(?<![\d.,])(?:19|20)\d\d(?!\d|[.,]\d)")


def without_years(text: str, people: re.Pattern, plain: set[str]) -> str:
    """Leave out numbers like 2019, unless their part of the sentence only counts people.

    That is so if a word for people follows, or if nothing but `plain` words stands around it.
    In doubt it is a year: the caller then asks again instead of saving a wrong number.
    """

    def words(part: str) -> set[str]:
        return set(re.findall(r"[a-zäöüß]+", part))

    def read(part: re.Match) -> str:
        clause = part[0]
        if words(clause) <= plain and (words(clause) or words(text) <= plain):
            return clause
        return _YEAR.sub(lambda year: year[0] if people.match(clause, year.end()) else " ", clause)

    return re.sub(r"(?:[^.,;:!?]|[.,](?=\d))+", read, text)


@dataclass(frozen=True)
class Places:
    """How a language says where people work. The first three stand behind a number."""

    things: re.Pattern  # "Two offices" are no people.
    away: re.Pattern  # "40 work from home" and "40 are not in the office".
    here: re.Pattern
    of_them: re.Pattern  # "120, 40 of them": the smaller number is part of the larger one.
    just_named: re.Pattern  # The same before a number: "120, of whom 40".
    share_away: re.Pattern  # "Half of them", "two thirds" or "30 percent work from home".
    each: re.Pattern  # "Three floors with 30 people each"


_NUMBER = re.compile(r"(?<![\d.,:/])\d{1,6}(?!\d|[.,:/]\d)")


def people_on_site(text: str, places: Places) -> set[int]:
    """The numbers that can be the people on site. Empty if that is not clear, so it is asked.

    Only one sum is done: "120, 40 of them work from home" leaves 80.
    """
    here, away, other = set(), set(), set()
    things = part_is_away = False
    for number in _NUMBER.finditer(text):
        value, end = int(number[0]), number.end()
        if places.things.match(text, end):
            things = True
        elif at_home := places.away.match(text, end):
            away.add(value)
            named = places.just_named.search(text[: number.start()])
            part_is_away |= bool(named or places.of_them.search(at_home[0]))
        elif places.here.match(text, end):
            here.add(value)
        else:
            other.add(value)
    if things and places.each.search(text):
        return set()
    if places.share_away.search(text):
        return here
    if not away:
        return here if here and places.of_them.search(text) else here | other
    total = here | other
    if part_is_away and len(total) == len(away) == 1:
        rest = min(total) - min(away)
        return {rest} if rest > 0 else set()
    return here  # "We are 120, 40 work from home": together, or besides?
