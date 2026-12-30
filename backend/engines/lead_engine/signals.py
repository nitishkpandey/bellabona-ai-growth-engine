"""Office and HR vacancies, openings and moves, and what speaks against each of them.

How long a signal counts is one rule here, for discovery, scoring and outreach. Three dates are
kept apart:
* event_date: the day of the move, or the day a job advert was published. Only this shows age.
* checked_on: the day somebody read the page. It never makes old news current.
* today: the day of the decision.
"""

import calendar
import datetime as dt
import re
from dataclasses import dataclass, replace

from django.conf import settings as project
from django.core.exceptions import ValidationError

from .decision_makers import redact
from .german_text import JOB_TITLE_MARK, MONTH, MONTHS, city_pattern, has, other_cities, sentences

VACANCY, MOVE = "office_or_hr_vacancy", "office_opening_or_move"


def closing_day(text: str) -> str | None:
    """The first day or month in the dates on file. "" without any, None if nobody can read them."""
    parts = [part.strip() for part in text.split(";")]
    parts = [part for part in parts if part and not part.startswith("reported on ")]
    try:
        for part in parts:
            if not re.fullmatch(r"\d{4}-\d\d(-\d\d)?", part):
                return None
            dt.date.fromisoformat(part if len(part) == 10 else f"{part}-01")
    except ValueError:
        return None  # Such as 31 February.
    return min(parts, default="")


def is_over(day: str, today: dt.date) -> bool:
    """Whether a day, or the last day of a month, has come. Without a date it has."""
    if len(day) == 7:
        year, month = int(day[:4]), int(day[5:])
        day += f"-{calendar.monthrange(year, month)[1]}"
    return day <= str(today)


@dataclass(frozen=True)
class Signal:
    type: str
    scope: str
    excerpt: str
    event_date: dt.date | None = None
    reason: str = ""  # Why it is not current: expired, planned, cancelled, old or undated.
    reported_on: dt.date | None = None  # The article's date. The move was that day or before it.


OFFICE_JOB = r"office[- ]?manage|büroleit|büroassisten|teamassisten|empfangs|personalreferent"
OFFICE_JOB += (
    r"|personalleit|personalsachbearbeit|\bHR\b|human resources|recruiter|facility[- ]?manage"
)
OFFICE_JOB += r"|workplace[- ]?manage|personalentwick|büromanagement|people (?:and|&|\+) culture"
# "Ausbildung zum ..." is a trainee place; "Personalreferent Ausbildung" is a real HR job.
_NOT_OFFICE_JOB = r"ausbildung zu[mr]?\b|auszubildende\w*\b.{0,12}\bzu[mr]?\b|"
_NOT_OFFICE_JOB += (
    r"^\W*(?:(?:stellenangebot|stellenbezeichnung)\W+)?(?:ausbildung|auszubildend|azubi|intern\b)|"
)
_NOT_OFFICE_JOB += r"praktikum|praktikant|werkstud|\btrainee\b|"
_NOT_OFFICE_JOB += r"berat|consult|\bentwickler|softwareentwick|develop|\bsales\b|vertrieb"
_FILLED = r"bereits (?:\w+ )?besetzt|nicht mehr (?:verfügbar|ausgeschrieben)|no longer available"


_AGENCY = r"für (?:unsere[nr]?|eine[nr]?) (?:\w+ )?(?:kunden|mandanten|auftraggeber)|im auftrag"
_AGENCY += r"|arbeitnehmerüberlassung|personalvermittlung"
_PLACE = r"(?:büro|standort|niederlassung|firmensitz|(?:unternehmens)?zentrale|firmengebäude"
_PLACE += r"|büroräume|räumlichkeit|bürogebäude)(?:s|n|en)?\b"
_MOVE = rf"neue[nrsm]?\s(?:\w+\s)?{_PLACE}|\b{_PLACE}\s(?:\w+\s){{0,4}}eröffn"
_MOVE += r"|\bumzug\b|umgezogen"
_SEAT = r"(?:firmen|unternehmens)?(?:standort|sitz)"
_MOVE += rf"|\b(?:wechsel|verlagerung|verlegung) (?:\w+ ){{0,2}}{_SEAT}e?s\b"
_MOVE += rf"|\b{_SEAT}\s(?:\w+\s){{0,8}}verlegt\b"
_DATE = rf"\d{{1,2}}\.\s?(?:\d{{1,2}}\.|{MONTH})\s?\d{{4}}"
_DATE_LINE = re.compile(rf"(?:{_DATE}|(?:19|20)\d\d(?:\s?[-–—]\s?(?:19|20)\d\d)?)", re.I)


def signal_age_limits(settings: dict) -> dict[str, int]:
    """Days per signal type. The campaign's outreach settings override the project's defaults."""
    changes = (settings.get("outreach") or {}).get("signal_max_age_days", {})
    if not isinstance(changes, dict) or any(
        type(days) is not int or days < 0 for days in changes.values()
    ):
        raise ValidationError("signal_max_age_days needs a whole number of days per signal type.")
    return {**project.SIGNAL_MAX_AGE_DAYS, **changes}


def why_not_fresh(
    kind: str,
    event_date: dt.date | None,
    checked_on: dt.date,
    today: dt.date,
    limits: dict[str, int],
) -> str:
    """Empty for a current signal. Otherwise: old, planned, undated or not tracked."""
    if kind not in limits:
        return "not tracked"
    if event_date:
        if not event_date <= checked_on <= today:
            return "planned"  # Nobody has read about it since the day itself.
        return "old" if (today - event_date).days > limits[kind] else ""
    # A vacancy without a date is still evidence while the employer lists it. A move is not.
    listed = kind == VACANCY and 0 <= (today - checked_on).days <= limits[kind]
    return "" if listed else "undated"


def _event_date(sentence: str) -> dt.date | None:
    """Only a complete published date counts. A missing day is never filled in."""
    if match := re.search(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?(20\d\d)\b", sentence):
        day, month, year = map(int, match.groups())
    elif match := re.search(rf"\b(\d{{1,2}})\. ({MONTH}) (20\d\d)", sentence, re.I):
        day, year = int(match[1]), int(match[3])
        month = MONTHS.split().index(match[2].lower()) + 1
    else:
        return None
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


_ENGLISH = {"january": "januar", "february": "februar", "march": "märz", "may": "mai"}
_ENGLISH |= {"june": "juni", "july": "juli", "october": "oktober", "december": "dezember"}
_ANY_DATE = rf"\d{{1,2}}\.?\s?(?:\d{{1,2}}\.|{MONTH})\s?(?:20)?\d\d\b|20\d\d-\d\d-\d\d"
_DEADLINE = r"(?:bewerbungsfrist|bewerbungsschluss|bewerbungsende|einsendeschluss|closing date"
_DEADLINE += r"|bewerb\w* (?:\w+ ){0,4}bis|(?:application )?deadline|apply (?:by|before|until))"
_CLOSED = r"(?:bewerbungsfrist|ausschreibung|stelle) (?:ist )?(?:bereits )?(?:abgelaufen|beendet)"
_CANCELLED = r"abgesagt|gestoppt|verworfen|storniert|cancell?ed"
_DENIED = r"\bnicht\b(?! nur)|\bkeine?n? (?:umzug|neue)"
_DONE = r"\b(?:wurden?|haben|hat|ist|sind)\b(?:(?!\b(?:wird|werden|soll|sollen|will)\b).)*"
_DONE += (
    r"\b(?:eröffnet|bezogen|umgezogen|eingezogen|verlegt)\b(?!,? (?:wird|werden|soll|sollen)\b)"
)
_DONE += r"|\beröffneten?\b|\b(?:be)?zogen wir\b|\bwir (?:be)?zogen\b"
_DONE += r"|\bmit der (?:\w+ )?(?:eröffnung|einweihung|inbetriebnahme)\b"
_DONE += r"(?:(?!\b(?:wird|werden|soll|sollen|will)\b).)*\b(?:hat|haben|ist|sind)\b"
_PLAN = r"\b(?:wird|werden|soll|sollen|will|wollen|plan\w*|geplant\w*|voraussichtlich|künftig"
_PLAN += r"|demnächst|bald|zukünftig|vorgesehen|verschoben|postponed)\b"


# "The new office was closed again", but not "during the move the office stays closed".
_SHUT = rf"\b{_PLACE}.*\b(?:geschlossen|aufgegeben|aufgelöst)\b"
_SHUT += rf"|\b(?:schließung|auflösung|aufgabe) (?:\w+ ){{0,3}}{_PLACE}"
_OPEN_AGAIN = r"\b(?:blieb\w*|bleib\w*|vorübergehend|umzugs?|umgezogen)\b"
# News about a customer's office. "Für unsere Kunden" in the plural is the employer's own voice.
_OTHER = r"(?:geschäfts)?(?:kunde|mandant|klient|partner|auftraggeber)"
_OTHERS = rf"\b(?:unser|ein) (?:\w+ )?{_OTHER}\b|\bunsere (?:\w+ )?(?:kund|mandant|klient)in\b"
_OTHERS += rf"|\beine[rs]? unserer (?:\w+ )?{_OTHER}(?:n|en|innen)?\b"
_OTHERS += rf"|\b(?:unseres|eines) (?:\w+ )?{_OTHER}(?:n|en|s)\b"
_OTHERS += rf"|\b(?:für|bei|von) (?:unser|ein)e[nm] (?:\w+ )?{_OTHER}(?:n|en)?\b"
_OWN = rf"\bunser\w* (?:(?!{_OTHER})\w+ ){{0,2}}(?:{_PLACE}|umzug)"


def _expired(advert: str, today: dt.date) -> bool:
    """Only a published deadline before the day of reading. A start date is not a deadline."""
    dates = []
    english = rf"\b({'|'.join(_ENGLISH)})\b"
    advert = re.sub(english, lambda m: _ENGLISH[m[0].lower()], advert, flags=re.I)
    period = rf"({_ANY_DATE})(?:\s?(?:bis|-|–|to)\s?({_ANY_DATE}))?"  # Its last day counts.
    for match in re.finditer(rf"{_DEADLINE}\D{{0,30}}?{period}", advert, re.I):
        written = re.sub(r"\.(\d\d)$", r".20\1", re.sub(r"\s", "", match[2] or match[1]))
        written = re.sub(rf"\.?({MONTH})", r". \1 ", written, flags=re.I)
        try:
            dates.append(dt.date.fromisoformat(written))
        except ValueError:
            dates.append(_event_date(written))
    dates = [date for date in dates if date]
    return has(_CLOSED, advert) or bool(dates) and max(dates) < today


def _not_done(sentence: str, today: dt.date) -> str:
    """Whether an opening or move is somebody else's, cancelled, closed again or only planned.

    Empty if it may be current.
    """
    if has(_OTHERS, sentence) and not has(_OWN, sentence):
        return "another company"
    done = has(_DONE, sentence)
    if has(_SHUT, sentence) and not done and not has(_OPEN_AGAIN, sentence):
        return "cancelled"
    if has(_CANCELLED, sentence) or (has(_DENIED, sentence) and not done):
        return "cancelled"
    date = _event_date(sentence)
    if date and date > today:
        return "planned"
    later = any(int(year) > today.year for year in re.findall(r"\b(20\d\d)\b", sentence))
    for month, year in re.findall(rf"\b({MONTH}) (20\d\d)\b", sentence, re.I):
        number = MONTHS.split().index(month.lower()) + 1
        later = later or (int(year), number) > (today.year, today.month)
    if done and (date or not later):
        return ""
    return "planned" if later or has(_PLAN, sentence) else ""


_WORKPLACE = r"(?:^|[|•·–—,;(])\W*(?:arbeitsort|einsatzort|dienstort|dienstsitz|arbeitsstätte"
_WORKPLACE += r"|beschäftigungsort|standort|ort|(?:job |work(?:ing)? |office )?location"
_WORKPLACE += r"|place of work)(?: ?\([^)]*\))?"
_TO_BE_FILLED = r"\bam (?:standort|arbeitsort|dienstort) (.{2,60}?) (?:zu besetzen|gesucht)\b"
_FOOTER = r"^\W*(?:impressum|imprint|legal notice|kontakt|contact|datenschutz|copyright|anschrift"
_FOOTER += r"|firmensitz|hauptsitz|sitz der|(?:weitere|ähnliche) (?:jobs|stellen))|^\s*(?:©|\(c\))"


def _workplace(lines: list[str]) -> str:
    """The first explicitly labelled place of work in these lines, or nothing."""
    for number, line in enumerate(lines):
        if match := re.search(rf"{_WORKPLACE}\s*(?::|\s[–-]\s)\s*(\S.*)", line, re.I):
            # Another label or part of the line may follow, such as the company's address.
            return re.split(r"\s*[|;•·]|[.,]?\s+\w+:", match[1])[0]
        if match := re.search(_TO_BE_FILLED, line, re.I):
            return match[1]
        if re.search(rf"^{_WORKPLACE}\W*$", line, re.I) and number + 1 < len(lines):
            return lines[number + 1]
    return ""


def _advert_ends(lines: list[str]) -> dict[int, int]:
    """For each line with a job title, the line where the next advert begins."""
    ends, titles = {}, [n for n, line in enumerate(lines) if has(JOB_TITLE_MARK, line)]
    stops = [*titles, len(lines)][1:]
    places = [_workplace(lines[n:stop]) for n, stop in zip(titles, stops, strict=True)]
    for at in range(len(titles) - 1, -1, -1):
        end, after = len(lines), at + 1
        if after < len(titles):
            title, other = lines[titles[at]], lines[titles[after]]
            repeated = title in other or other in title
            # A repeated title is the same advert, unless it is offered at another workplace.
            same = repeated and not (places[at] and places[after] and places[at] != places[after])
            end = ends[titles[after]] if same else titles[after]
            places[at] = places[at] or (places[after] if same else "")
        ends[titles[at]] = end
    return ends


def _vacancy_scope(title: str, near: str, workplace: str, city: str) -> str:
    """A labelled workplace decides. Without one, the city must stand in or next to the title."""
    here, elsewhere = has(city_pattern(city), title), has(other_cities(city), title)
    if workplace:
        # "Close to the city" is not in the city.
        place = re.sub(
            rf"\b(?:bei|nahe|nähe|near|\w*raum|\w*region) (?:{city_pattern(city)})",
            "",
            workplace,
            flags=re.I,
        )
        local = has(
            city_pattern(city, endings=""), place
        )  # A street is often named after another town.
        # A work arrangement alone does not contradict the city in the title.
        local = local or (here and workplace.strip().casefold() == "hybrid")
    else:
        local = has(city_pattern(city), near)
    return "city" if local and (here or not elsewhere) else "unspecified"


def why_not_current(signal_type: str, excerpt: str, today: dt.date) -> str:
    """What the saved words of a signal say against it: expired, planned or cancelled."""
    if signal_type == VACANCY:
        return "expired" if has(_FILLED, excerpt) or _expired(excerpt, today) else ""
    return _not_done(excerpt, today)


def signals(text: str, city: str, kind: str, today: dt.date) -> list[Signal]:
    """Office or HR vacancies on career pages, and office openings or moves anywhere.

    Nothing in the words speaks against them. `judged_signals` also asks for a date.
    """
    return [s for s in _signals(text, city, kind, today, signal_age_limits({})) if not s.reason]


def past_or_planned(text: str, city: str, kind: str, today: dt.date) -> list[Signal]:
    """Expired vacancies and old, planned or cancelled moves. For review, never a signal."""
    return [s for s in _signals(text, city, kind, today, signal_age_limits({})) if s.reason]


_LONG_AGO = (
    r"\bvor (?:\w+ ){1,3}(?:jahr|monat)|\bdamals|\bseinerzeit|\bseit\b|\bbereits (?:im|in)\b"
)
_LONG_AGO += r"|\b(?:letzt|vergangen|vorig)\w+ jahr|\b(?:anfang|beginn) (?:des|dieses) jahres"
_LONG_AGO += r"|\bfrüh(?:jahr|ling)|\bquartal"
_DAY = rf"\b(\d{{1,2}})\.\s?(?:(\d{{1,2}})\.|({MONTH})\b)(?:\s?(\d{{4}}))?"


def _last(month: int, published: dt.date) -> dt.date:
    """The last day of a month named without a year, as an article of that day means it."""
    year = published.year - (month > published.month)
    return min(published, dt.date(year, month, calendar.monthrange(year, month)[1]))


def _dated_by_article(signal: Signal, published: dt.date) -> tuple[Signal, dt.date | None]:
    """A completed move without a full date, and the last day on which it can have happened."""
    words = signal.excerpt
    years = {int(year) for year in re.findall(r"\b((?:19|20)\d\d)\b", words)}
    if not has(_DONE, words) or has(_LONG_AGO, words) or years - {published.year}:
        return signal, None
    event, latest = None, published
    if match := re.search(_DAY, words, re.I):
        month = int(match[2]) if match[2] else MONTHS.split().index(match[3].lower()) + 1
        year = int(match[4] or published.year)
        try:
            event = dt.date(year, month, int(match[1]))
            if event > published and not match[4]:
                event = event.replace(year=year - 1)
        except ValueError:
            return signal, None  # No such day, so nobody knows which one was meant.
        latest = event
    elif months := re.findall(rf"\b({MONTH})\b", words, re.I):
        latest = max(_last(MONTHS.split().index(m.lower()) + 1, published) for m in months)
    return replace(signal, event_date=event, reported_on=published), latest


def judged_signals(
    text: str,
    city: str,
    kind: str,
    read_on: dt.date,
    limits: dict[str, int],
    published: dt.date | None = None,
) -> list[Signal]:
    """Every signal found, with the reason if it does not count under the campaign's limits.

    `published` is the date of a news article. It dates a completed move that has no day of its
    own, and stays apart from the day of the move. A plan never becomes current through it.
    """
    judged = []
    for s in _signals(text, city, kind, read_on, limits):
        day = s.event_date
        if s.type == MOVE and not s.reason and not s.event_date and published:
            s, day = _dated_by_article(s, published) if published <= read_on else (s, None)
        judged.append(
            s
            if s.reason
            else replace(s, reason=why_not_fresh(s.type, day, read_on, read_on, limits))
        )
    return judged


_POSTED = r"(?:veröffentlicht|ausgeschrieben|online|eingestellt|posted|published)"
_POSTED += r"(?: (?:am|seit|on|since))?\W{0,3}"


def _published(advert: str) -> dt.date | None:
    """The labelled day an advert was published. A start date is not one."""
    match = re.search(rf"\b{_POSTED}({_DATE})", advert, re.I)
    return _event_date(match[1]) if match else None


def _latest_day(sentence: str, heading: str) -> dt.date | None:
    """The last day on which the reported event can have happened, as far as dates are given."""
    for words in (sentence, heading):
        if exact := _event_date(words):
            return exact
        days = []
        for month, year in re.findall(rf"\b({MONTH}) (20\d\d)\b", words, re.I):
            number = MONTHS.split().index(month.lower()) + 1
            days.append(dt.date(int(year), number, calendar.monthrange(int(year), number)[1]))
        days = days or [dt.date(int(y), 12, 31) for y in re.findall(r"\b(20\d\d)\b", words)]
        if days:
            return max(days)
    return None


def _signals(
    text: str, city: str, kind: str, today: dt.date, limits: dict[str, int]
) -> list[Signal]:
    results = {}
    lines = text.splitlines()
    if kind == "career":
        ends = _advert_ends(lines)
        first = min(ends, default=0)
        only_job = bool(ends) and ends[first] == len(lines)
        # Some lists print the workplace above each title.
        above = first and _workplace(lines[first - 1 : first])
        above = above and not _workplace(lines[max(ends) :])
        seen = set()
        for index, end in sorted(ends.items()):
            line = lines[index]
            if (line, end) in seen:
                continue  # The title is repeated within its own advert.
            seen.add((line, end))
            if not has(OFFICE_JOB, line) or len(line) > 200 or has(_NOT_OFFICE_JOB, line):
                continue
            advert = lines[index:end]
            footer = next((n for n, other in enumerate(advert) if has(_FOOTER, other)), len(advert))
            near = " ".join(advert[: min(footer, 3)])
            # A line above belongs to this job unless another job stands before it.
            # A labelled workplace there is judged below, or it is the previous job's.
            before = lines[index - 1] if index else ""
            if not has(JOB_TITLE_MARK, " ".join(lines[max(0, index - 2) : index])):
                near = near if _workplace([before]) else f"{before} {near}"
            # The end of an advert may be announced anywhere in it, never above the title.
            whole = text if only_job else "\n".join(advert)
            if has(_AGENCY, near) or has(_FILLED, whole):
                continue
            place = _workplace([before] if above else advert[:footer])
            if has(_AGENCY, " ".join(advert[:footer])):
                place = ""  # Probably the workplace at a client.
            scope = _vacancy_scope(line, near, place, city)
            reason = "expired" if _expired(whole, today) else ""
            found = Signal(VACANCY, scope, redact(line), _published(whole), reason)
            results.setdefault((line, end), found)
    heading = ""
    for sentence in sentences(text):
        if _DATE_LINE.fullmatch(sentence):
            heading = sentence  # In news lists and timelines it dates everything below it.
            continue
        if not (has(_MOVE, sentence) and has(city_pattern(city), sentence)) or len(sentence) > 400:
            continue
        year = r"\b((?:19|20)\d\d)\b"
        years = [int(y) for y in re.findall(year, sentence) or re.findall(year, heading)]
        if years and max(years) < today.year - 1:
            continue  # Company history, not a current reason to talk.
        scope = "unspecified" if has(other_cities(city), sentence) else "city"
        reason, latest = _not_done(sentence, today), _latest_day(sentence, heading)
        if not reason and latest and (today - latest).days > limits[MOVE]:
            reason = "old"
        found = Signal(MOVE, scope, redact(sentence), _event_date(sentence), reason)
        results.setdefault(sentence, found)
    return list(dict.fromkeys(results.values()))
