"""Canteens and lunch benefits in the words of a company page."""

from dataclasses import dataclass

from .german_text import city_pattern, has, other_cities, sentences

_CANTEEN = r"kantine|(?:betriebs|mitarbeiter|firmen|werks|personal)restaurant|\bcanteen\b"
_CANTEEN += r"|betriebsgastronomie"
_FORMER = r"\bfrüher|damals|ehemal|formerly"
_SUBSIDY = r"(?:essens?(?:geld)?|kantinen)zuschu|(?:essens|restaurant)gutschein|mahlzeitenzuschu"
_SUBSIDY += r"|verpflegungszuschu|zuschuss zum (?:mittag)?essen|bezuschuss\w* (?:\w+ ){0,3}\w*essen"
_SUBSIDY += r"|(?:lunch|meal) (?:allowance|voucher|subsid|benefit)"
_FOOD = r"mitarbeiterverpflegung|kostenlose\w* (?:mittagessen|verpflegung)|free lunch"
_FOOD += r"|gemeinsame\w* (?:mittagessen|lunch)"


def canteen(text: str, city: str) -> tuple[str, list[str]]:
    """Return yes, no, unknown or conflict for this city, with the sentences used."""
    word = _CANTEEN
    own = r"\b(unser\w*|eigene\w*|hauseigene\w*|gibt es|verfüg\w*|haben|bieten|keine?)\b"
    answers, quotes = set(), []
    for sentence in sentences(text):
        if has(word, sentence) and has(own, sentence) and has(city_pattern(city), sentence):
            if has(_FORMER, sentence) or has(_SUBSIDY, sentence):
                continue
            if has(other_cities(city), sentence):
                continue  # Which of the cities has the canteen is not clear.
            denied = has(rf"\bkeine?\w? (?:\w+ )?(?:{word})", sentence)
            if has(r"\bkunden\b", sentence) or (
                not denied and has(r"\b(?:nicht|keine?\w?)\b", sentence)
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
    for sentence in sentences(text):
        if has(r"\bkund|\bgäste|customer", sentence) or has(_FORMER, sentence):
            continue
        if len(sentence) > 400:
            continue
        local = has(city_pattern(city), sentence)
        if has(_SUBSIDY, sentence):
            value = "meal subsidy"
        elif has(_CANTEEN, sentence):
            value = "canteen mentioned" if local else "canteen mentioned, site not stated"
        elif has(_FOOD, sentence):
            value = "food offered"
        else:
            continue
        notes.setdefault(sentence, MealNote(value, "city" if local else "unspecified", sentence))
    return list(notes.values())
