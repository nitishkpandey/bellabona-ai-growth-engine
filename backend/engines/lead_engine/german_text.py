"""What the readers of German company pages share: sentences, months, numbers and city names."""

import re

from crm.coverage import CITY_NAMES, names_of, same_place

JOB_TITLE_MARK = r"\((?:(?:[mwfdx](?:\s*[/|,*]\s*)?){2,4}|all genders)\)"


NUMBER = r"\d{1,3}(?:[.,]\d{3})+|\d+"


MONTHS: str = "januar februar märz april mai juni juli august september oktober november dezember"
MONTH = MONTHS.replace(" ", "|")


def sentences(text: str) -> list[str]:
    # A full stop before a month name belongs to the date.
    month = "|".join(name.capitalize() for name in MONTHS.split())
    parts = re.split(rf"\n+|(?<=[.!?])\s+(?!(?:{month})\b)(?=[A-ZÄÖÜ])", text)
    return [part.strip() for part in parts if part.strip()]


def has(pattern: str, text: str) -> bool:
    return bool(re.search(pattern, text, re.I))


def city_pattern(city: str, endings: str = "(?:er|s)?") -> str:
    """Any name of the city as a word of its own, by default also with its usual endings."""
    return rf"(?<![^\W\d_])(?:{'|'.join(map(_city_name, names_of(city)))}){endings}(?![^\W\d_])"


def _city_name(name: str) -> str:
    pattern = re.escape(name)
    if name.casefold() in CITY_NAMES["also_a_word"]:  # The capital letter tells them apart.
        pattern = f"(?-i:{re.escape(name[0].upper())}){re.escape(name[1:])}"
    if name.casefold() == "frankfurt":
        pattern += r"(?!\s*(?:\(Oder\)|/\s*Oder|(?:an der )?Oder\b))"
    return pattern


def other_cities(city: str) -> str:
    others = [
        city_pattern(name) for name in CITY_NAMES["large_cities"] if not same_place(name, city)
    ]
    return rf"\b(?:{'|'.join(others)})"
