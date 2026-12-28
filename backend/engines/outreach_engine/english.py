"""Read plain English statements with fixed rules. The same questions as in german.py."""

import datetime as dt
import re

from .named_time import NamedTime, Parts, next_date, next_days, settle

_NEVER = r"(?:do not|don't|never|please not)"
_CALL = r"(?:call|conversation|phone call|line)"
_STAY = re.compile(
    rf"\b{_NEVER}\s(?:\w+\s){{0,2}}(?:hang up|disconnect"
    rf"|(?:end|finish|stop|cut off|leave) (?:the|this|our) {_CALL})(?: (?:yet|now|on me))*\b"
    r"|\b(?:stay|hold|hang) on the line\b",
    re.I,
)
_FILLER = re.compile(r"\b(?:please|no|wait|just|a|moment|hold on|yet|now|oh)\b", re.I)
_REFUSAL = re.compile(
    r"(?:\bnot|\bnever|n't)\s(?:\w+\s){0,2}interested\b|\bno (?:\w+ )?interest\b"
    r"|\b(?:have|see|got) no need\b"
    r"|\b(?:do not|don't) think\s(?:\w+\s)?(?:we're|we are|i'm|i am)\s(?:\w+\s)?interested\b"
    r"|(?<!\bi )(?<!\bwe )\b(?:do not|don't|never|stop)\s(?:(?:ever|please|you)\s){0,2}"
    r"(?:call|contact|phone|ring|bother|email)(?:ing)?\b"
    # "Don't call before ten" names a time, and "don't call it a canteen" a word.
    r"(?!\s(?:it|that|him|her|them)\b)"
    r"(?![^.!?]*\b(?:before|until|after|between|on|at|during|today|tomorrow|if|without)\b)"
    r"|(?:\bnot|n't)\s(?:\w+\s)?to be (?:contacted|called|phoned|bothered)\b"
    r"|\b(?:do not|don't) want you to (?:call|contact|phone|ring|bother)\b"
    r"|\b(?:take|remove|delete) (?:me|us|my number|our number) (?:off|from)\b"
    r"|\bleave (?:me|us) alone\b"
    r"|\b(?:end|finish|stop|terminate|close) (?:the|this|our) (?:phone )?(?:call|conversation)\b"
    r"|\b(?:do not|don't) (?:want|wish) to\s(?:\w+\s)?(?:continue|talk|speak|go on|carry on)\b"
    r"|\bhang(?:ing)? up\b"
    r"|^\W*no,? (?:thanks|thank you)\b(?:\W+(?:very much|good ?bye|bye))*\W*$"
    r"|^\W*(?:(?:please )?stop(?: it| now| please| that)*|good ?bye|bye(?: bye)?)\W*$",
    re.I,
)
_DOUBLE_NEGATIVE = re.compile(
    r"(?:\bnot|n't)\s(?:\w+\s)?that (?:i|we|they|it|there|our)\b[^.!?]{0,20}(?:\bnot|\bno|n't)\b",
    re.I,
)
# "Not interested in a canteen, but delivery would be good" turns down one thing, not the call.
_ONE_THING = re.compile(
    r"\b(?:interested|interest|need) (?:in|for)\b[^.!?]*?(?:[.!?]\s*)?"
    r"\b(?:but|however|though)\b(?P<wish>.*)",
    re.I | re.S,
)
_WISH = re.compile(r"\b(?:good|interesting|great|like|love|useful|helpful|works?|suits?)\b", re.I)
_FAREWELL = re.compile(
    r"\b(?:have a )?(?:good|great|nice) (?:day|evening|week|weekend|one)\b", re.I
)

# "Track record" and "for the record" are not about this call.
_RECORDING = re.compile(
    r"\b(?:recording|recorded|re-record)\b|\b(?:tape|taping|taped)\b|\btranscri\w+"
    r"|(?<!we )(?<!they )\b(?:do not|don't|never|not)\s(?:\w+\s){0,2}record\b"
    r"|\b(?:save|store|keep) (?:(?:this|the|my|our) (?:call|conversation|audio|voice|data)"
    r"|any(?:thing| of (?:this|that|it)))\b"
    r"|\brecord (?:me|us|this|that|it|the|our|my|what|anything|any)\b|\brecord\W*$",
    re.I,
)
_OTHER_RECORD = re.compile(
    r"\b(?:track|a|on|for the|off the|world) records?\b"
    r"|\b(?:we|they) (?:do not |don't |never )?record\b",
    re.I,
)
# "I need my manager's approval" is about a purchase.
_CONSENT = re.compile(
    r"\bconsent\b|\bmy (?:permission|approval)\b|\bgive (?:you )?(?:permission|approval)\b", re.I
)
_OTHERS_CONSENT = re.compile(
    r"\b(?:consent|permission|approval)\s(?:from|of|by) (?!me\b|mine\b)\w+(?: \w+)?", re.I
)
_MICROPHONE = r"\b(?:microphones?|mics?|mikes?)\b"
_MICROPHONE_OFF = re.compile(
    rf"\b(?:turn|switch|shut|put)(?:ing)?\b[^.!?]*{_MICROPHONE}[^.!?]*\boff\b"
    rf"|\b(?:turn|switch|shut)(?:ing)? (?:off|down) [^.!?]*{_MICROPHONE}"
    rf"|\b(?:mute|stop|disable|close|kill)\b[^.!?]*{_MICROPHONE}"
    rf"|{_MICROPHONE} (?:to be |being )?(?:(?:turned |switched |shut )?off|muted|disabled)\b",
    re.I,
)
_KEEP_ON = re.compile(
    rf"\b{_NEVER}\s(?:\w+\s){{0,2}}(?:(?:turn|switch|shut)\b[^.!?]*\boff|mute|stop|disable)\b", re.I
)
_NO_OBJECTION = re.compile(
    r"\b(?:do not|don't|wouldn't|would not) (?:really )?(?:mind|object)\b"
    r"|\bno (?:problems?|objections?|worries|issues?)\b|\bnothing against\b"
    r"|\b(?:do not|don't) have (?:any|a) (?:problems?|objections?|issues?)\b",
    re.I,
)
_STOP = re.compile(
    r"\b(?:not|never|no|n't|without|stop\w*|delete|erase|destroy|cancel|withdraw\w*|revoke\w*"
    r"|object|refuse|forbid|pause|end|take back|turn off|switch off|quit)\b|n't\b",
    re.I,
)
_DELETE_ALL = re.compile(
    r"\b(?:delete|erase|destroy)\b[^.!?]*\b(?:everything|all|that|this|it|data)\b", re.I
)
_FINE = re.compile(r"\b(?:yes|yeah|okay|ok|sure|fine|happy|of course|certainly|agree)\b", re.I)
_UNEASY = re.compile(
    r"\?|\b(?:but|however|although|rather|prefer|uncomfortable|uneasy|strange|weird|not|avoid"
    r"|bothers?|do you have to|really|unless|if)\b|n't\b",
    re.I,
)
_YES = re.compile(
    r"\b(?:yes|yeah|yep|yup|sure|certainly|absolutely|definitely|agreed|exactly|of course"
    r"|confirm(?:ed)?|suits (?:me|us)|works for (?:me|us)|that works)\b",
    re.I,
)
# Any doubt, condition, contrast or question makes a yes unclear.
_DOUBT = re.compile(
    r"\?|n't\b|\b(?:no|nope|not|never|but|however|although|maybe|perhaps|possibly|probably"
    r"|rather|instead|if|unless|or|first|later|earlier|think|guess|suppose|believe|hope\w*"
    r"|could|would|should|might|may be|must|have to|need to|let me|moment|wait|check|see"
    r"|depends|before|until|except|provisional\w*|tentative\w*|stop)\b",
    re.I,
)
_POLITE = re.compile(
    r"\bthat(?:'d| would) (?:be (?:fine|great|good|perfect|lovely|ideal)|work|suit)\b", re.I
)
_STRONG_YES = re.compile(r"\bno problem(?: at all)?\b", re.I)
# The words a pure confirmation may contain, besides the appointment itself.
# fmt: off
_AGREEMENT = {
    "yes", "yeah", "yep", "yup", "sure", "certainly", "absolutely", "definitely", "agreed",
    "exactly", "of", "course", "confirm", "confirmed", "i", "we", "that", "this", "the", "it",
    "is", "s", "ll", "works", "work", "suits", "suit", "me", "us", "for", "with", "fine", "good",
    "great", "perfect", "perfectly", "lovely", "ideal", "okay", "ok", "all", "right", "thank",
    "thanks", "you", "very", "much", "please", "date", "time", "slot", "appointment", "day",
    "meeting", "at", "on", "in", "o", "clock", "a", "m", "p", "am", "pm", "and", "past", "half",
    "quarter", "noon", "central", "european", "so", "sounds", "well", "then", "just", "exact",
    "let", "do", "does", "book", "would", "be", "d", "th", "st", "nd", "rd"
}
# fmt: on
_GO_ON_RECORDING = _AGREEMENT | {
    *("may", "can", "go", "ahead", "continue", "keep", "carry", "recording", "record", "call"),
    *("conversation", "happy", "still"),
}
_LOOSE_TIME = re.compile(
    r"\b(?:morning|afternoon|evening|lunchtime|early|late|week|weekend|month|sometime|any ?time"
    r"|whenever|half past|quarter)\b",
    re.I,
)
_NO = re.compile(r"\b(?:no|nope|not|never|bad|unfortunately|afraid)\b|n't\b", re.I)

_UNITS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ORDINALS = [
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
    "eleventh",
    "twelfth",
    "thirteenth",
    "fourteenth",
    "fifteenth",
    "sixteenth",
    "seventeenth",
    "eighteenth",
    "nineteenth",
    "twentieth",
]
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]


def _plain(text: str) -> str:
    return text.replace("’", "'")


def after_wish_to_stay(text: str) -> str | None:
    """What is left after "please don't hang up", or None if nobody asked for that."""
    text = _plain(text)
    if not _STAY.search(text):
        return None
    rest = _STAY.sub(" ", text)
    return rest if re.search(r"\w", _FILLER.sub(" ", rest)) else ""


def is_refusal(text: str) -> bool:
    text = _STAY.sub(" ", _plain(text))
    one = _ONE_THING.search(text)
    if one and _WISH.search(_FAREWELL.sub(" ", one["wish"])) and not _NO.search(one["wish"]):
        text = one["wish"]
    return bool(_REFUSAL.search(text)) and not _DOUBLE_NEGATIVE.search(text)


def _mentions_recording(text: str) -> bool:
    text = _OTHERS_CONSENT.sub(" ", _OTHER_RECORD.sub(" ", text))
    return bool(_RECORDING.search(text) or _CONSENT.search(text) or _DELETE_ALL.search(text))


def withdraws_recording(text: str) -> bool:
    """A clear wish to end the recording or to take the consent back."""
    text = _NO_OBJECTION.sub(" ", _plain(text))
    if _MICROPHONE_OFF.search(text):
        return not _KEEP_ON.search(text)
    return bool(_STOP.search(text)) and _mentions_recording(text)


def doubts_recording(text: str) -> bool:
    """Speaks about the recording without agreeing to it and without clearly ending it."""
    text = _plain(text)
    if withdraws_recording(text):
        return False
    plain = _NO_OBJECTION.sub(" ", text)
    fine = (plain != text or _FINE.search(text)) and not _UNEASY.search(plain)
    return _mentions_recording(text) and not fine


def agrees_to_recording(text: str) -> bool:
    """A yes to the question whether the recording may go on, and nothing else."""
    return _only_yes(text, _GO_ON_RECORDING)


def is_clear_yes(text: str) -> bool:
    """A short yes without any doubt, condition or question."""
    text = _plain(text)
    plain = _STRONG_YES.sub(" ", _POLITE.sub(" ", text))
    return bool(_YES.search(text)) and not _DOUBT.search(plain) and len(text.split()) <= 18


def _only_yes(text: str, known: set[str]) -> bool:
    words = re.findall(r"[a-z]+", _STRONG_YES.sub(" ", _plain(text)).lower())
    return is_clear_yes(text) and all(word in known or _is_number(word) for word in words)


def confirms(text: str) -> bool:
    """A clear yes that says nothing else, apart from repeating the appointment.

    "Yes, that is my job" is a yes to another question, so it must not confirm an appointment.
    """
    return _only_yes(text, _AGREEMENT | {*DAYS, *MONTHS})


def is_no(text: str) -> bool:
    return bool(_NO.search(_plain(text)))


def leaves_time_open(text: str) -> bool:
    """Mentions a day or time too loosely to know which appointment is meant."""
    return bool(_LOOSE_TIME.search(text))


def _is_number(word: str) -> bool:
    return word in _UNITS or word in _TENS or word in _ORDINALS or word in ("hundred", "thousand")


def _ordinals_to_digits(text: str) -> str:
    """ "The twenty-ninth" and "the 29th" both become "the 29th"."""
    for ten, tens in ((20, "twenty"), (30, "thirty")):
        for unit, name in enumerate(_ORDINALS[:9], 1):
            text = re.sub(rf"\b{tens}[- ]{name}\b", f"{ten + unit}th", text)
    text = re.sub(r"\bthirtieth\b", "30th", text)
    for number, name in enumerate(_ORDINALS, 1):
        text = re.sub(rf"\b{name}\b", f"{number}th", text)
    return text


_NUMBER_WORDS = "|".join([*_UNITS, *_TENS, "hundred", "thousand"])
_SPOKEN = re.compile(
    rf"\b(?:an? (?=hundred|thousand))?(?:{_NUMBER_WORDS})"
    rf"(?:(?:[- ]| and )(?:{_NUMBER_WORDS}))*\b"
)


def _words_to_digits(text: str) -> str:
    """ "A hundred and twenty" becomes "120". "Ten thirty" stays two numbers: "10 30"."""

    def read(match: re.Match) -> str:
        numbers, total, part, last = [], 0, 0, 0
        started = False
        for word in re.findall(r"[a-z]+", match[0]):
            if word in ("a", "an", "and"):
                continue
            if word in ("hundred", "thousand"):
                if word == "hundred":
                    part = (part or 1) * 100
                else:
                    total, part = (total + (part or 1)) * 1000, 0
                last, started = 1000, True
                continue
            value = _UNITS.index(word) if word in _UNITS else 20 + 10 * _TENS.index(word)
            joins = last >= 100 or (last >= 20 and 0 < value < 10)
            if started and not joins:
                numbers.append(total + part)
                total = part = 0
            part, last, started = part + value, value, True
        return " ".join(map(str, [*numbers, total + part]))

    return _SPOKEN.sub(read, text)


def people_mentioned(text: str) -> set[int]:
    """Whole numbers in the statement, without shares, prices, times of day, years and periods."""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", _plain(text).lower())
    text = re.sub(r"\b1\b(?!,\d)", " ", _words_to_digits(text))  # "We have one canteen."
    text = re.sub(
        r"[€$£]\s?\d[\d.,]*|\S+\s?(?:%|€|(?:percent|per cent|euros?|cents?)\b)", " ", text
    )
    text = re.sub(r"\b\d{1,2}(?::\d\d)?\s?(?:[ap]\.?\s?m\b\.?|o'?clock\b)", " ", text)
    text = re.sub(r"\b(?:since|in) (?:19|20)\d\d\b", " ", text)
    text = re.sub(
        r"(?:\S+ (?:to|or|and|of|out of|out of the) )?\S+ (?:working )?"
        r"(?:days?|weeks?|months?|years?|hours?|minutes?|times)\b",
        " ",
        text,
    )
    return {int(n) for n in re.findall(r"(?<![\d,.:/])\d{1,6}(?![\d:/]|[.,]\d)", text)}


_MONTH = "|".join(MONTHS)
_AFTER = r"(?:\s?([ap])\.?\s?m\b\.?)?"
_TIMES = [
    re.compile(rf"\b(half|quarter) (past|to) (\d{{1,2}})(?: o'?clock\b)?{_AFTER}"),
    re.compile(r"\b(\d{1,2})(?:[:.](\d\d)| (\d\d))?\s?([ap])\.?\s?m\b\.?"),
    re.compile(r"\b(\d{1,2}) o'?clock\b()()()"),
    re.compile(r"\b(\d{1,2}):(\d\d)\b()()"),
    re.compile(r"\bat (\d{1,2})(?:\.(\d\d)| (\d\d))?\b(?!\d|th\b|[./]\d)()"),
]
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_DATES = [
    re.compile(rf"\b{_DAY}(?: day)?(?: of)? ({_MONTH})\b(?:,? (\d{{4}}))?"),
    re.compile(rf"\b({_MONTH}) (?:the )?{_DAY}\b(?![:.]\d)(?:,? (\d{{4}}))?"),
]
_CONTRAST = re.compile(r"\b(?:not|instead|rather|better|prefer)\b|n't\b")


def _take_times(text: str) -> tuple[set[dt.time], str]:
    """Clock times, and the text without them."""
    found = set()

    def add(match: re.Match, hour: int, minute: int, half_day: str | None) -> str:
        if hour > 23 or minute > 59 or (half_day and not 1 <= hour <= 12):
            return match[0]
        if half_day:
            hour = hour % 12 + 12 * (half_day == "p")
        elif 1 <= hour <= 6:
            hour += 12  # Nobody proposes an office appointment at three in the morning.
        found.add(dt.time(hour, minute))
        return " "

    def fraction(match: re.Match) -> str:
        part, side, hour, half_day = match.groups()
        minutes = {"half": 30, "quarter": 15}[part]
        if side == "past":
            return add(match, int(hour), minutes, half_day)
        before = int(hour) - 1 or 12
        if half_day and before == 11:  # "Quarter to twelve p.m." is still in the morning.
            half_day = "a" if half_day == "p" else "p"
        return add(match, before, 60 - minutes, half_day)

    def clock(match: re.Match) -> str:
        hour, minute, later, half_day = match.groups()
        return add(match, int(hour), int(minute or later or 0), half_day)

    text, noon = re.subn(r"\b(?:12 )?(?:noon|midday)\b", " ", text)
    if noon:
        found.add(dt.time(12))
    text = _TIMES[0].sub(fraction, text)
    for pattern in _TIMES[1:]:
        text = pattern.sub(clock, text)
    return found, text


def _take_dates(text: str, current: dt.date, today: dt.date) -> tuple[set[dt.date], bool, str]:
    """Calendar dates, whether one is impossible or incomplete, and the text without them."""
    parts = []
    for pattern in _DATES:
        for first, second, year in pattern.findall(text):
            day, month = (first, second) if first.isdigit() else (second, first)
            parts.append((int(day), MONTHS.index(month) + 1, int(year or 0)))
        text = pattern.sub(" ", text)
    found, wrong = set(), bool(re.search(r"\b\d{1,2}[/.-]\d{1,2}\b", text))  # Day or month first?
    for day, month, year in parts:
        try:
            date = dt.date(year, month, day) if year else next_date(day, month, current, today)
            found.add(date)
        except ValueError:
            wrong = True
    for day in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)\b", text):
        if int(day) == current.day:
            found.add(current)
        else:
            wrong = True  # The month is missing.
    text = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)\b", " ", text)
    # "You may" and "may I" are no month.
    alone = re.sub(r"\b(?:you|i|we|they|it|that) may\b|\bmay (?:i|we)\b", " ", text)
    return found, wrong or bool(re.search(rf"\b(?:{_MONTH})\b", alone)), text


def read_time(text: str, current: dt.datetime, today: dt.date) -> NamedTime:
    """The appointment a statement names. An explicit date always counts as it was said."""
    text = _words_to_digits(_ordinals_to_digits(_plain(text).lower()))
    clock = r"(?:\s?[ap]\.?\s?m\b| o'?clock|[:.]\d)"
    text = re.sub(rf"\b(?:that|this|the) 1\b(?!{clock})", " ", text)  # "That one works."
    weekdays = {n for n, name in enumerate(DAYS) if re.search(rf"\b{name}s?\b", text)}
    next_week = bool(re.search(r"\bnext week\b", text))
    days = next_days(weekdays, current.date(), today, next_week)
    if "day after tomorrow" in text:
        days.add(today + dt.timedelta(2))
    elif "tomorrow" in text:
        days.add(today + dt.timedelta(1))
    times, rest = _take_times(text)
    dates, wrong, rest = _take_dates(rest, current.date(), today)
    parts = Parts(
        times=times,
        dates=dates,
        days=days,
        weekdays=weekdays,
        wrong=wrong or "week after" in text,  # Too rare to guess which one is meant.
        leftover=bool(re.search(r"\d", rest)),
        contrast=bool(_CONTRAST.search(text)),
    )
    return settle(parts, current)


def slot_words(slot: dt.datetime) -> str:
    """The appointment as it is spoken, from a time in the campaign's time zone."""
    hour = slot.hour % 12 or 12
    clock = f"{hour}:{slot.minute:02}" if slot.minute else str(hour)
    half_day = "a.m." if slot.hour < 12 else "p.m."
    clock = "12 noon" if (slot.hour, slot.minute) == (12, 0) else f"{clock} {half_day}"
    day, month = DAYS[slot.weekday()].capitalize(), MONTHS[slot.month - 1].capitalize()
    zone = "Central European Summer Time" if slot.dst() else "Central European Time"
    return f"{day}, {slot.day} {month} {slot.year}, at {clock} {zone}"


def price_words(low_cents: int, high_cents: int) -> str:
    low, high = (divmod(cents, 100) for cents in (low_cents, high_cents))
    return " to ".join(f"{euros} euros {cents:02}" for euros, cents in (low, high))
