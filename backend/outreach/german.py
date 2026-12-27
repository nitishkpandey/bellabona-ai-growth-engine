"""Read plain German statements with fixed rules: refusal, a clear yes, numbers and times."""

import datetime as dt
import re
from dataclasses import dataclass

_REFUSAL = re.compile(
    r"\bkein(?:e|en|erlei)?\s(?:\w+\s)?(?:interesse|bedarf)\b|\bnicht\s(?:\w+\s)?interessiert\b"
    r"|\b(?:nicht mehr|nie wieder|nie mehr)\s(?:\w+\s){0,3}"
    r"(?:an(?:rufen)?|anzurufen|kontaktier\w*|zu kontaktieren|melden|belästig\w*)\b"
    r"|\b(?:ruf\w*|meld\w*|kontaktier\w*)\s(?:\w+\s){0,4}(?:nicht mehr|nie wieder|nie mehr)\b"
    r"|\blass\w* (?:sie )?(?:mich|uns) (?:\w+ )?in ruhe\b"
    r"|\b(?:von|aus) (?:ihrer|der|ihrem|dem) (?:\w*liste|verteiler)\b"
    r"|^\W*(?:nein|nee)\W+(?:vielen )?dank\w*\W*$",
    re.I,
)
_DOUBLE_NEGATIVE = re.compile(r"\bnicht\b[^.!?]{0,20}\bdass\b|\bnicht (?:etwa )?kein", re.I)
_RECORDING = re.compile(r"\b(?:auf(?:zu)?(?:nehm|zeichn)|aufnahme|mit(?:zu)?schn)\w*", re.I)
_STOP = re.compile(r"\b(?:nicht|kein\w*|stopp\w*|aufhören|auf|beende\w*|lösch\w*)\b", re.I)
_YES = re.compile(
    r"\b(?:ja|jawohl|passt|einverstanden|bestätig\w*|abgemacht|in ordnung|genau)\b", re.I
)
# Any doubt, condition, contrast or question makes a yes unclear.
_DOUBT = re.compile(
    r"\?|\b(?:nein|nee|nicht|kein\w*|aber|allerdings|vielleicht|eventuell|möglicherweise|eher"
    r"|lieber|sondern|wenn|falls|sofern|oder|erst|noch|moment|später|überleg\w*|glaub\w*|denk\w*"
    r"|schau\w*|muss|müsste\w*|könnte\w*|würde\w*|weiß|mal|sehen|unter vorbehalt|statt\w*)\b",
    re.I,
)
# The words a pure confirmation may contain, besides the appointment itself.
# fmt: off
_AGREEMENT = {
    "ja", "jawohl", "passt", "passen", "einverstanden", "bestätige", "bestätigt", "abgemacht",
    "in", "ordnung", "genau", "gern", "gerne", "sehr", "gut", "prima", "super", "perfekt",
    "danke", "vielen", "dank", "bitte", "das", "der", "den", "die", "dieser", "diesen",
    "termin", "zeitpunkt", "so", "machen", "wir", "ich", "es", "ist", "geht", "mir", "uns",
    "am", "um", "uhr", "halb", "und", "auch", "natürlich", "klar", "sicher", "dann", "bis",
    "nehme", "nehmen", "damit"
}
# fmt: on
_LOOSE_TIME = re.compile(
    r"\b(?:\w*vormittag\w*|\w*nachmittag\w*|\w*abends?|früh\w*|mittags?|woche\w*|monat\w*"
    r"|(?:am|den|der) (?:\d+|\w+ten)|\d+\.)(?!\w)",
    re.I,
)
_NO = re.compile(r"\b(?:nein|nee|nicht|kein\w*|schlecht|ungünstig)\b", re.I)

_UNITS = [
    "null",
    "ein",
    "zwei",
    "drei",
    "vier",
    "fünf",
    "sechs",
    "sieben",
    "acht",
    "neun",
    "zehn",
    "elf",
    "zwölf",
    "dreizehn",
    "vierzehn",
    "fünfzehn",
    "sechzehn",
    "siebzehn",
    "achtzehn",
    "neunzehn",
]
_TENS = ["zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig"]
DAYS = ["montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag"]
MONTHS = [
    "januar",
    "februar",
    "märz",
    "april",
    "mai",
    "juni",
    "juli",
    "august",
    "september",
    "oktober",
    "november",
    "dezember",
]


def is_refusal(text: str) -> bool:
    return bool(_REFUSAL.search(text)) and not _DOUBLE_NEGATIVE.search(text)


def withdraws_recording(text: str) -> bool:
    return bool(_RECORDING.search(text) and _STOP.search(text))


def is_clear_yes(text: str) -> bool:
    """A short yes without any doubt, condition or question."""
    return bool(_YES.search(text)) and not _DOUBT.search(text) and len(text.split()) <= 14


def confirms(text: str) -> bool:
    """A clear yes that says nothing else, apart from repeating the appointment.

    "Yes, that is my job" is a yes to another question, so it must not confirm an appointment.
    """
    words = re.findall(r"[a-zäöüß]+", text.lower())
    known = _AGREEMENT | {*DAYS, *MONTHS}
    return is_clear_yes(text) and all(w in known or _word_number(w) is not None for w in words)


def is_no(text: str) -> bool:
    return bool(_NO.search(text))


def leaves_time_open(text: str) -> bool:
    """Mentions a day or time too loosely to know which appointment is meant."""
    return bool(_LOOSE_TIME.search(text))


def _word_number(word: str) -> int | None:
    word = {"eins": "ein", "eine": ""}.get(word, word)
    if word in _UNITS:
        return _UNITS.index(word)
    if word in _TENS:
        return 20 + 10 * _TENS.index(word)
    if "hundert" in word:
        before, after = word.split("hundert", 1)
        count = _word_number(before) if before else 1
        rest = _word_number(after.removeprefix("und")) if after else 0
        return None if count is None or rest is None else count * 100 + rest
    for ten in _TENS:
        unit = word.removesuffix(f"und{ten}")
        if unit != word and unit in _UNITS:
            return 20 + 10 * _TENS.index(ten) + _UNITS.index(unit)
    return None


def people_mentioned(text: str) -> set[int]:
    """Whole numbers in the statement, without percentages and times of day."""
    text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text.lower())
    text = re.sub(r"\S+\s?(?:%|prozent\b|uhr\b)", " ", text)
    numbers = {int(n) for n in re.findall(r"(?<![\d,.])\d{1,6}(?![\d,])", text)}
    # "ein" and "eine" are articles far more often than a number of people.
    words = (_word_number(w) for w in re.findall(r"[a-zäöüß]+", text) if w not in ("ein", "eine"))
    return numbers | {n for n in words if n is not None}


@dataclass(frozen=True)
class NamedTime:
    """What a statement says about the appointment. Missing parts come from the proposal."""

    moment: dt.datetime | None = None  # None: no day or time was named, or it is unclear.
    unclear: bool = False  # Impossible, contradicting or several dates.
    leftover: bool = False  # Contains a number that is no part of the appointment.


_MONTH = "|".join(MONTHS)
_NUMBER = r"(\d{1,2}|[a-zäöüß]+)"
_TIMES = [
    re.compile(rf"\b(halb) {_NUMBER}\b()"),
    re.compile(
        rf"(?<![\d.])()\b{_NUMBER}(?:[:.](\d\d))? ?uhr\b"
        rf"(?: (\d\d(?!\. ?(?:\d|{_MONTH}))|[a-zäöüß]+)\b)?"
    ),
    re.compile(r"()\b(\d{1,2}):(\d\d)\b"),
    re.compile(rf"()\bum (?!ein\b){_NUMBER}(?:[:.](\d\d))?\b(?!\.?\d|\. ?(?:{_MONTH}))"),
]
# A two-digit year only directly after the month: "3.3.27", but "3.3. 10 Uhr" is a time.
_DATE = re.compile(
    rf"\b(\d{{1,2}})\. ?(?:({_MONTH})\b|(\d{{1,2}})\b\.?)(?:[ ,]{{0,2}}(\d{{4}})|(\d\d))?(?!\d)"
)
_DAY_ONLY = re.compile(rf"\b(?:am|den|der|dem|zum|(?:{'|'.join(DAYS)}),?) (\d{{1,2}})\.(?!\d)")
_CONTRAST = re.compile(r"\b(?:nicht|kein\w*|statt\w*|sondern|lieber|besser)\b")


def _take_times(text: str) -> tuple[set[dt.time], str]:
    """Clock times, and the text without them."""
    found = set()

    def take(match: re.Match) -> str:
        half, hour_text, minute_text, *after = match.groups()
        hour = int(hour_text) if hour_text.isdigit() else _word_number(hour_text)
        rest = after[0] if after and after[0] else ""
        later = int(rest) if rest.isdigit() else _word_number(rest)
        minute = 30 if half else int(minute_text or later or 0)
        if hour is None or not bool(half) <= hour <= 23 + bool(half) or minute > 59:
            return match[0]
        hour -= bool(half)
        if 1 <= hour <= 6:
            hour += 12  # Nobody proposes an office appointment at three in the morning.
        found.add(dt.time(hour, minute))
        return f" {rest} " if later is None else " "

    for pattern in _TIMES:
        text = pattern.sub(take, text)
    return found, text


def _take_dates(text: str, current: dt.date, today: dt.date) -> tuple[set[dt.date], bool, str]:
    """Calendar dates, whether one is impossible or incomplete, and the text without them."""
    parts = [
        (int(day), MONTHS.index(name) + 1 if name else int(number), int(year or short or 0))
        for day, name, number, year, short in _DATE.findall(text)
    ]
    text = _DATE.sub(" ", text)
    years = {int(year) for year in re.findall(r"\b20\d\d\b", text)} if parts else set()
    if parts:
        text = re.sub(r"\b20\d\d\b", " ", text)
    found, wrong = set(), False
    for day, month, year in parts:
        year += 2000 if 0 < year < 100 else 0
        if len(years | {year} - {0}) > 1:
            wrong = True  # Two different years.
            continue
        year = year or next(iter(years), 0)
        try:
            if year:
                found.add(dt.date(year, month, day))
            elif (day, month) == (current.day, current.month):
                found.add(current)
            else:
                date = dt.date(today.year, month, day)
                found.add(date if date >= today else date.replace(year=today.year + 1))
        except ValueError:
            wrong = True
    for day in _DAY_ONLY.findall(text):
        if int(day) == current.day:
            found.add(current)
        else:
            wrong = True  # The month is missing.
    text = _DAY_ONLY.sub(" ", text)
    return found, wrong or bool(re.search(rf"\b(?:{_MONTH})\b", text)), text


def _relative_days(text: str, current: dt.date, today: dt.date) -> tuple[set[dt.date], set[int]]:
    """Days named without a date, and the weekdays among them."""
    weekdays = {n for n, name in enumerate(DAYS) if re.search(rf"\b{name}s?\b", text)}
    found = {today + dt.timedelta((n - today.weekday() - 1) % 7 + 1) for n in weekdays}
    if current.weekday() in weekdays:  # This means the proposal, not the same day a week earlier.
        found = {day for day in found if day.weekday() != current.weekday()} | {current}
    if "übermorgen" in text:
        found.add(today + dt.timedelta(2))
    elif not weekdays and re.search(r"(?<!am )(?<!guten )\bmorgen\b", text):
        found.add(today + dt.timedelta(1))
    return found, weekdays


def _without_rejected[Part](options: set[Part], proposed: Part) -> set[Part]:
    """In "nicht Dienstag, lieber Mittwoch" the rejected proposal is not the wish."""
    return options - {proposed} if len(options) > 1 else options


def read_time(text: str, current: dt.datetime, today: dt.date) -> NamedTime:
    """The appointment a statement names. An explicit date always counts as it was said."""
    text = text.lower()
    contrast = bool(_CONTRAST.search(text))
    days, weekdays = _relative_days(text, current.date(), today)
    times, rest = _take_times(text)
    dates, wrong, rest = _take_dates(rest, current.date(), today)
    if contrast:
        times = _without_rejected(times, current.time())
        dates = _without_rejected(dates, current.date())
        days = _without_rejected(days, current.date())
        weekdays = weekdays - {current.weekday()}
    if wrong or len(times) > 1 or len(dates) > 1 or (not dates and len(days) > 1):
        return NamedTime(unclear=True)
    if dates:
        [day] = dates
        if weekdays - {day.weekday()} or (not weekdays and days - {day} and not contrast):
            return NamedTime(unclear=True)  # "Mittwoch, der 3." although the third is a Friday.
        days = dates
    words = re.findall(r"[a-zäöüß]+", rest)
    leftover = bool(re.search(r"\d", rest)) or any(
        _word_number(word) is not None for word in words if word not in ("ein", "eine")
    )
    if not times and not days:
        return NamedTime(leftover=leftover)
    day, time = next(iter(days), current.date()), next(iter(times), current.time())
    return NamedTime(dt.datetime.combine(day, time, current.tzinfo), leftover=leftover)
