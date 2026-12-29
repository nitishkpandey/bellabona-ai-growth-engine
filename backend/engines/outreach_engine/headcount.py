"""Tell a year from a number of people. The same for every language."""

import re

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
