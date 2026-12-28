"""Read plain German statements with fixed rules: refusal, a clear yes, numbers and times."""

import datetime as dt
import re

from .named_time import NamedTime, Parts, next_date, next_days, settle

_REFUSAL = re.compile(
    r"\bkein(?:e|en|erlei)?\s(?:\w+\s)?(?:interesse|bedarf)\b|\bnicht\s(?:\w+\s)?interessiert\b"
    r"|\b(?:nicht mehr|nie wieder|nie mehr)\s(?:\w+\s){0,3}"
    r"(?:an(?:rufen)?|anzurufen|kontaktier\w*|zu kontaktieren|melden|belästig\w*)\b"
    r"|\b(?:ruf\w*|meld\w*|kontaktier\w*)\s(?:\w+\s){0,4}"
    r"(?:nicht (?:mehr|wieder|noch einmal)|nie wieder|nie mehr)\b"
    r"|\bruf\w*\s(?:\w+\s){0,4}nicht\s(?:\w+\s){0,2}an\W*$"
    r"|\bnicht\W+dass\s(?:\w+\s){1,3}(?:anruf\w*|kontaktier\w*|belästig\w*)\b"
    r"|\blass\w* (?:sie )?(?:mich|uns) (?:\w+ )?in ruhe\b"
    r"|\b(?:von|aus) (?:ihrer|der|ihrem|dem) (?:\w*liste|verteiler)\b"
    r"|^\W*(?:nein|nee)\W+(?:vielen )?dank\w*\W*$"
    r"|\bnicht\s(?:\w+\s){0,3}"
    r"(?:weiter(?:zu)?(?:reden|sprechen|machen|telefonieren|führen)|fort(?:zu)?(?:setzen|führen))\b"
    r"|\b(?:beend\w*|abbrech\w*)\s(?:\w+\s){0,3}(?:gespräch|telefonat|anruf)\b"
    r"|\b(?:gespräch|telefonat|anruf)\s(?:(?!nicht\b)\w+\s){0,3}(?:beend\w*|abbrech\w*)\b"
    r"|\bleg\w*\s(?:\w+\s){0,2}auf\W*$|\bbrech\w*\s(?:\w+\s){0,3}ab\W*$",
    re.I,
)
# "Bitte legen Sie nicht auf" asks for the opposite of a refusal.
_STAY = re.compile(
    r"\bleg\w*\s(?:\w+\s){0,2}nicht\s(?:\w+\s){0,2}auf\b|\bnicht\s(?:\w+\s)?auflegen\b"
    r"|\bbeend\w*\s(?:\w+\s){0,3}(?:gespräch|telefonat|anruf)\s(?:\w+\s){0,2}nicht\b"
    r"|\b(?:gespräch|telefonat|anruf)\s(?:\w+\s){0,2}nicht\s(?:\w+\s)?beenden\b"
    r"|\bbleib\w*\s(?:\w+\s){0,2}(?:dran|in der leitung|am apparat)\b",
    re.I,
)
_FILLER = re.compile(r"\b(?:bitte|nein|halt|stopp|moment|warten sie|noch|doch|jetzt)\b", re.I)
_DOUBLE_NEGATIVE = re.compile(r"\bnicht\b[^.!?]{0,20}\bdass\b|\bnicht (?:etwa )?kein", re.I)
# "We do not want you to call" is a plain refusal, "we do not want you to think" is not.
_UNWANTED = re.compile(
    r"\b(?:möchte\w*|woll\w*|will|wünsch\w*)\b[^.!?]{0,15}\bnicht\W+dass\b"
    r"(?![^.!?]*\b(?:denk|glaub|mein)\w*)",
    re.I,
)
# "No interest in a canteen, but delivery would be good" turns down one thing, not the call.
_ONE_THING = re.compile(
    r"\bkein(?:e|en|erlei)?\s(?:\w+\s)?(?:interesse|bedarf) an\b[^.!?]*?"
    r"(?:[.!?]\s*)?\b(?:aber|sondern|jedoch|dafür)\b(?P<wish>.*)",
    re.I | re.S,
)
_WISH = re.compile(r"\b(?:gut|interessant|spannend|gerne?|passt|passen|super|prima)\b", re.I)
_FAREWELL = re.compile(
    r"\bmach\w* (?:sie )?(?:es |'?s )gut\b|\balles gute?\b"
    r"|\b(?:gerne? )?(?:einen? )?(?:schön|gut)\w* (?:tag|abend|woche|wochenende)\b",
    re.I,
)
# What a statement about the recording mentions. "Aufnehmen" also means taking on suppliers, so
# without one of these words it counts only if it is about this conversation.
_RECORDING = re.compile(
    r"\b(?:auf(?:zu|ge)?zeichn|aufnahme|mit(?:zu|ge)?schn|tonband|mit(?:zu|ge)?lauf)\w*"
    r"|\b(?:ge)?speicher(?:n|t|e|st|ung)\b",
    re.I,
)
_MICROPHONE_OFF = re.compile(
    r"\bmikro(?:fon)?s?\W+(?:bitte\W+)?aus\b"
    r"|\b(?:schalt|mach|stell|dreh)\w*\b(?![^.!?]*\bnicht\b)[^.!?]*\bmikro(?:fon)?s?\b"
    r"[^.!?]*\b(?:ab|aus)\b"
    r"|\bmikro(?:fon)?s?\b(?![^.!?]*\bnicht\b)[^.!?]*"
    r"\b(?:ab|aus)(?:zu|ge)?(?:schalt|mach|stell|dreh)\w*",
    re.I,
)
# "Without the approval of the management" is about their decision, not about this recording.
_OTHERS_CONSENT = re.compile(
    r"\b(?:einwilligung|zustimmung|einverständnis\w*|erlaubnis)\s"
    r"(?:de[rs]|vo[nm]|meine\w*|unsere\w*)\s(?:\w+\s)?"
    r"(?:geschäft\w*|chef\w*|vorstand\w*|betriebsr[aä]t\w*|leitung|personal\w*)",
    re.I,
)
_CONSENT = re.compile(
    r"\b(?:einwilligung|zustimmung|einverständnis\w*|erlaubnis)\b",
    re.I,
)
_DISAGREES = re.compile(r"\bnicht\s(?:\w+\s)?einverstanden\b", re.I)
_TAKE_UP = re.compile(
    r"\bauf(?:zu|ge)?(?:nehm|nomm)\w*|\b(?:nehm|nimm)\w*\b[^.!?]*\bauf\s*(?:[.!?,]|$)", re.I
)
_SPLIT_VERB = re.compile(  # "Zeichnen Sie das nicht auf."
    r"\b(?:zeichne|schneide)\w*\b[^.!?]*\b(?:auf|mit)\s*(?:[.!?,]|$)", re.I
)
_THIS_CALL = re.compile(
    r"\b(?:sie|mich|das|dies\w*|es|gespräch\w*|telefonat\w*|anruf\w*|stimme|gesagte\w*)\b"
    r"|\baufgenommen werden\b",
    re.I,
)
_BUSINESS = re.compile(
    r"\b(?:\w*(?:lieferant|anbieter|(?<!se)kund|partner|bestellung|preis|kosten|termin|angebot|vertr[aä]g"
    r"|mitarbeit|liste|verteiler)\w*|zeit(?:punkt)?|uhrzeit|tag)\b",
    re.I,
)
_SWITCH_OFF = re.compile(
    r"\b(?:schalt|mach|stell|dreh|lehn|brech)\w*\b[^.!?]*\b(?:ab|aus)\b"
    r"|\b(?:ab|aus)(?:zu|ge)?(?:schalt|mach|stell|dreh|lehn|brech)\w*",
    re.I,
)
_NO_OBJECTION = re.compile(
    r"\bkein\w*\s(?:\w+\s)?(?:problem\w*|einw[aä]nd\w*|bedenken)\b|\bnichts dagegen\b"
    r"|\bstör\w*\s(?:\w+\s){0,2}nicht\b",
    re.I,
)
# Behind a polite "yes" or "all right", these still make it an objection.
_UNEASY = re.compile(
    r"\?|\b(?:aber|allerdings|jedoch|eigentlich|ungern|lieber|unangenehm\w*|komisch\w*|unwohl"
    r"|nicht|stör\w*|vermeid\w*|muss das)\b",
    re.I,
)
_FINE = re.compile(r"\b(?:ja|okay|ok|gerne?|gut|in ordnung|(?<!nicht )einverstanden)\b", re.I)
_REVOKE = re.compile(
    r"\bnicht (?:mehr|länger) einverstanden\b"
    r"|^(?!.*\b(?:vertr[aä]g\w*|bestell\w*|termin\w*|angebot\w*)\b).*\bwiderruf(?:e|en)\b",
    re.I | re.S,
)
_DELETE_ALL = re.compile(
    r"\b(?:lösch|vernicht)\w*\b[^.!?]*\b(?:alles|das|daten)\b"
    r"|\b(?:alles|das|daten)\b[^.!?]*\b(?:lösch|vernicht)\w*",
    re.I,
)
_STOP = re.compile(
    r"\b(?:nicht|nichts|kein\w*|ohne|stopp\w*|aufhören|beende\w*|lösch\w*|vernicht\w*|dagegen"
    r"|wider(?:sprech|spruch|sprich|ruf)\w*|verbiet\w*|verbot\w*|untersag\w*|verweiger\w*"
    r"|unterbrech\w*|unterbrich|pausier\w*|zurück\w*|entzieh\w*|hör\w*\s(?:\w+\s){0,2}auf)\b",
    re.I,
)
_YES = re.compile(
    r"\b(?:ja|jawohl|passt|einverstanden|bestätig\w*|abgemacht|in ordnung|genau"
    r"|selbstverständlich|natürlich|auf jeden fall)\b",
    re.I,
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
    "selbstverständlich", "wunderbar", "bestens", "hervorragend", "absolut", "definitiv",
    "ja", "jawohl", "passt", "passen", "einverstanden", "bestätige", "bestätigt", "abgemacht",
    "in", "ordnung", "genau", "gern", "gerne", "sehr", "gut", "prima", "super", "perfekt",
    "danke", "vielen", "dank", "bitte", "das", "der", "den", "die", "dieser", "diesen",
    "termin", "zeitpunkt", "so", "machen", "wir", "ich", "es", "ist", "geht", "mir", "uns",
    "am", "um", "uhr", "halb", "und", "auch", "natürlich", "klar", "sicher", "dann", "bis",
    "nehme", "nehmen", "damit", "okay", "ok", "klingt", "hört", "sich", "an"
}
# fmt: on
_STRONG_YES = re.compile(r"\bkein problem\b|\bauf jeden fall\b|\balles klar\b", re.I)
_GO_ON_RECORDING = _AGREEMENT | {
    "sie",
    "dürfen",
    "können",
    "weiter",
    "weiterhin",
    "ruhig",
    "auf",
    "aufnehmen",
    "aufzeichnen",
    "aufnahme",
    "aufzeichnung",
    "gespräch",
    "läuft",
    "laufen",
    "lassen",
}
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


def after_wish_to_stay(text: str) -> str | None:
    """What is left after "please do not hang up", or None if nobody asked for that."""
    if not _STAY.search(text):
        return None
    rest = _STAY.sub(" ", text)
    return rest if re.search(r"\w", _FILLER.sub(" ", rest)) else ""


def is_refusal(text: str) -> bool:
    text = _STAY.sub(" ", text)
    one = _ONE_THING.search(text)
    if one and _WISH.search(_FAREWELL.sub(" ", one["wish"])) and not _NO.search(one["wish"]):
        text = text[: one.start()] + one["wish"]
    reversed_meaning = _DOUBLE_NEGATIVE.search(text) and not _UNWANTED.search(text)
    return bool(_REFUSAL.search(text)) and not reversed_meaning


def _mentions_recording(text: str) -> bool:
    if _RECORDING.search(text) or _SPLIT_VERB.search(text):
        return True
    # A supplier or an appointment only explains the words of its own clause.
    return any(_means_this_call(part) for part in (text, *re.split(r"[.,:;!?]", text)))


def _means_this_call(text: str) -> bool:
    if _BUSINESS.search(text):
        return False
    about_us = re.search(r"\b(?:wir|uns\w*)\b", text, re.I) and not _THIS_CALL.search(text)
    taken_up = _TAKE_UP.search(text) and not about_us  # "We are not taking anybody on."
    return bool(taken_up or _CONSENT.search(text) or _DELETE_ALL.search(text))


def withdraws_recording(text: str) -> bool:
    """A clear wish to end the recording or to take the consent back."""
    text = _OTHERS_CONSENT.sub(" ", _NO_OBJECTION.sub(" ", text))
    if _REVOKE.search(text) or _MICROPHONE_OFF.search(text):
        return True
    ends = _STOP.search(text) or _SWITCH_OFF.search(text)
    return bool(ends) and _mentions_recording(text)


def doubts_recording(text: str) -> bool:
    """Speaks about the recording without agreeing to it and without clearly ending it."""
    if withdraws_recording(text):
        return False
    text = _OTHERS_CONSENT.sub(" ", text)
    if _DISAGREES.search(text) and not _BUSINESS.search(text):
        return True
    plain = _NO_OBJECTION.sub(" ", text)
    fine = (plain != text or _FINE.search(text)) and not _UNEASY.search(plain)
    return _mentions_recording(text) and not fine


def agrees_to_recording(text: str) -> bool:
    """A yes to the question whether the recording may go on, and nothing else."""
    if re.search(r"\blassen\b", text, re.I) and not re.search(r"\blaufen\b", text, re.I):
        return False  # "Lassen Sie das" asks to stop.
    return _only_yes(text, _GO_ON_RECORDING)


def is_clear_yes(text: str) -> bool:
    """A short yes without any doubt, condition or question."""
    plain = _STRONG_YES.sub(" ", text)
    return bool(_YES.search(text)) and not _DOUBT.search(plain) and len(text.split()) <= 14


def _only_yes(text: str, known: set[str]) -> bool:
    words = re.findall(r"[a-zäöüß]+", _STRONG_YES.sub(" ", text).lower())
    return is_clear_yes(text) and all(w in known or _word_number(w) is not None for w in words)


def confirms(text: str) -> bool:
    """A clear yes that says nothing else, apart from repeating the appointment.

    "Yes, that is my job" is a yes to another question, so it must not confirm an appointment.
    """
    return _only_yes(text, _AGREEMENT | {*DAYS, *MONTHS})


def is_no(text: str) -> bool:
    return bool(_NO.search(text))


def leaves_time_open(text: str) -> bool:
    """Mentions a day or time too loosely to know which appointment is meant."""
    half = re.search(r"\bhalb\b(?: (\w+))?", text, re.I)
    without_hour = half and _hour(half[1] or "") is None  # "Um halb" leaves out the hour.
    return bool(_LOOSE_TIME.search(text) or without_hour)


def _hour(word: str) -> int | None:
    return int(word) if word.isdigit() else _word_number(word.lower())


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
    """Whole numbers in the statement, without percentages, times of day and periods."""
    text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text.lower())
    text = re.sub(r"\S+\s?(?:%|€|(?:prozent|uhr|euro)\b)", " ", text)
    text = re.sub(r"\b(?:seit|jahr|anno) (?:19|20)\d\d\b", " ", text)
    text = re.sub(
        r"(?:\S+ (?:bis|oder|und|von) )?\S+ "
        r"(?:tage?n?|wochen?|monate?n?|jahre?n?|stunden?|minuten?|mal)\b",
        " ",
        text,
    )
    numbers = {int(n) for n in re.findall(r"(?<![\d,.])\d{1,6}(?![\d,])", text)}
    # "ein" and "eine" are articles far more often than a number of people.
    words = (_word_number(w) for w in re.findall(r"[a-zäöüß]+", text) if w not in ("ein", "eine"))
    return numbers | {n for n in words if n is not None}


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
        hour = _hour(hour_text)
        rest = after[0] if after and after[0] else ""
        later = int(rest) if rest.isdigit() else _word_number(rest)
        minute = 30 if half else int(minute_text or later or 0)
        if hour is None or not bool(half) <= hour <= 23 + bool(half) or minute > 59:
            return match[0]
        hour = hour - bool(half) or 12 * bool(half)  # "Halb eins" is half past twelve.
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
            date = dt.date(year, month, day) if year else next_date(day, month, current, today)
            found.add(date)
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
    next_week = bool(re.search(r"\bnächste\w* woche\b", text))
    found = next_days(weekdays, current, today, next_week)
    if "übermorgen" in text:
        found.add(today + dt.timedelta(2))
    elif not weekdays and re.search(r"(?<!am )(?<!guten )\bmorgen\b", text):
        found.add(today + dt.timedelta(1))
    return found, weekdays


def read_time(text: str, current: dt.datetime, today: dt.date) -> NamedTime:
    """The appointment a statement names. An explicit date always counts as it was said."""
    text = text.lower()
    contrast = bool(_CONTRAST.search(text))
    days, weekdays = _relative_days(text, current.date(), today)
    times, rest = _take_times(text)
    dates, wrong, rest = _take_dates(rest, current.date(), today)
    words = re.findall(r"[a-zäöüß]+", rest)
    leftover = bool(re.search(r"\d", rest)) or any(
        _word_number(word) is not None for word in words if word not in ("ein", "eine")
    )
    return settle(Parts(times, dates, days, weekdays, wrong, leftover, contrast), current)


def slot_words(slot: dt.datetime) -> str:
    """The appointment as it is spoken, from a time in the campaign's time zone."""
    day, month = DAYS[slot.weekday()].capitalize(), MONTHS[slot.month - 1].capitalize()
    clock = f"{slot.hour} Uhr" + (f" {slot.minute:02}" if slot.minute else "")
    zone = "Sommerzeit" if slot.dst() else "Zeit"
    return f"{day}, der {slot.day}. {month} {slot.year}, um {clock} mitteleuropäischer {zone}"


def price_words(low_cents: int, high_cents: int) -> str:
    low, high = (divmod(cents, 100) for cents in (low_cents, high_cents))
    return " bis ".join(f"{euros} Euro {cents:02}" for euros, cents in (low, high))
