"""Name and address comparison. Pure functions, no database."""

import math
import re
from difflib import SequenceMatcher

_LEGAL = r"\b(gmbh|ag|se|kgaa|kg|ohg|gbr|eg|ug|e k|ek|mbh|ltd|inc|partg|llp|co)\b"
SAME_SPOT_M = 100
SIMILAR = 0.85


def _plain(text: str) -> str:
    text = text.casefold().replace("&", " ").replace("+", " ")
    return re.sub(r"[^\w]+", " ", text).strip()


def split_name(name: str) -> tuple[str, str]:
    """Return the core name and its legal form, both normalised."""
    plain = _plain(name)
    legal = " ".join(re.findall(_LEGAL, plain))
    core = re.sub(r"\s+", " ", re.sub(_LEGAL, " ", plain)).strip()
    return (core, legal) if core else (plain, "")


def same_company(left: str, right: str) -> bool:
    """Equal names. Two different legal forms are two companies; a missing one is tolerated."""
    (core_a, legal_a), (core_b, legal_b) = split_name(left), split_name(right)
    return core_a == core_b and (legal_a == legal_b or not legal_a or not legal_b)


def similar_name(left: str, right: str) -> bool:
    a, b = split_name(left)[0], split_name(right)[0]
    contained = min(len(a), len(b)) >= 4 and (f" {a} " in f" {b} " or f" {b} " in f" {a} ")
    return contained or SequenceMatcher(None, a, b).ratio() >= SIMILAR


def mentions(text: str, name: str) -> bool:
    return f" {split_name(name)[0]} " in f" {_plain(text)} "


def address_key(address: str) -> str:
    text = re.sub(r"[–—]", "-", address.casefold())
    text = re.sub(r"stra(ß|ss)e\b|str\.", "str", text)
    return re.sub(r"[^\w-]+", "", text)


def contains_address(text: str, address: str) -> bool:
    """Whole house numbers only: "Weg 1" is not in "Weg 12"."""

    def spaced(value: str) -> str:
        value = re.sub(r"stra(ß|ss)e\b|str\.", "str ", re.sub(r"[–—]", "-", value.casefold()))
        return re.sub(r"[^\w-]+", " ", value).strip()

    return bool(address.strip()) and f" {spaced(address)} " in f" {spaced(text)} "


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    half = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6_371_000 * math.asin(math.sqrt(half))
