"""Keep names of people out of everything that is copied into a run, which nobody can erase."""

import re
from collections.abc import Iterable
from urllib.parse import unquote, urlsplit

from crm.contacts import plain_words


def _plain(text: str) -> str:
    """So that "/erika-beispiel" and "Erika Beispiel" are alike."""
    return f" {plain_words(unquote(text))} "


def with_last_names(names: Iterable[str]) -> list[str]:
    """Every person, longest first, and their last names."""
    known = {" ".join(name.split()) for name in names} - {""}
    return sorted(known | {name.split()[-1] for name in known}, key=lambda n: (-len(n), n))


def names_somebody(text: str, people: list[str], company: str) -> bool:
    """A last name that is also the company's name says nothing about a person."""
    known = _plain(company)
    return any(_plain(p) in _plain(text) and _plain(p) not in known for p in people)


def hide_names(text: str, people: list[str]) -> str:
    for person in people:
        spelling = re.escape(person)
        for pair in ("[äÄ]|ae", "[öÖ]|oe", "[üÜ]|ue", "ß|ss"):
            spelling = re.sub(pair, lambda _, both=pair: f"(?:{both})", spelling, flags=re.I)
        text = re.sub(rf"\b{spelling}\b", "[name removed]", text, flags=re.I)
    return text


def hide_page(page: str, people: list[str], company: str) -> str:
    """The address, or only the start page if the address itself names a person."""
    url = urlsplit(page)
    if names_somebody(f"{url.path} {url.query} {url.fragment}", people, company):
        return f"{url.scheme}://{url.netloc}/"
    return page
