"""The rules of the simulated call. No database, no audio and no model calls.

The model's reading of a statement helps to choose a reply. Refusal, consent, the confirmed
appointment and the outcome follow fixed rules, so a wrong reading can never create a booking.
"""

import datetime as dt
from dataclasses import asdict, dataclass, field, replace
from zoneinfo import ZoneInfo

from . import german
from .understanding import Understanding

QUESTIONS = ("attendance", "lunch", "decides")
MAX_TRIES = 3  # Then a question stays open and the call goes on.
MAX_MISSES = 3
MAX_REPEATS = 5  # How often the same appointment may be asked for again.
HARMLESS = {"confirm", "answer"}  # Anything else in a reply to a proposal needs another look.


@dataclass
class State:
    """Everything the call remembers. Saved as JSON after each turn."""

    stage: str = "questions"  # questions, slot, refusal or ended
    turn: int = 0
    attendance: int | None = None
    lunch: str | None = None
    decides: str | None = None
    unanswered: dict[str, int] = field(default_factory=dict)
    objections: dict[str, int] = field(default_factory=dict)
    open_questions: int = 0
    slot: str | None = None
    proposals: int = 0
    misses: int = 0
    errors: int = 0
    outcome: str | None = None
    last_reply: str = ""
    paused: bool = False  # Whether the recording may go on is being asked. Nothing is kept.

    def as_json(self) -> dict:
        return asdict(self)

    @property
    def pending(self) -> str | None:
        """The first question without an answer that may still be asked."""
        return next(
            (
                name
                for name in QUESTIONS
                if getattr(self, name) is None and self.unanswered.get(name, 0) < MAX_TRIES
            ),
            None,
        )


@dataclass(frozen=True)
class Script:
    """Wording plus the campaign facts it may state."""

    copy: dict
    persona: str
    offer: dict
    time_zone: str

    def price(self) -> str:
        low, high = (divmod(self.offer[f"{end}_cents"], 100) for end in ("min", "max"))
        return " bis ".join(f"{euros} Euro {cents:02}" for euros, cents in (low, high))

    def slot_words(self, slot: dt.datetime) -> str:
        slot = slot.astimezone(ZoneInfo(self.time_zone))
        day = german.DAYS[slot.weekday()].capitalize()
        month = german.MONTHS[slot.month - 1].capitalize()
        clock = f"{slot.hour} Uhr" + (f" {slot.minute:02}" if slot.minute else "")
        zone = "Sommerzeit" if slot.dst() else "Zeit"
        return f"{day}, der {slot.day}. {month} {slot.year}, um {clock} mitteleuropäischer {zone}"

    def say(self, name: str) -> str:
        return self.copy["say"][name].replace("{price}", self.price())

    def ask(self, state: State) -> str:
        """The next open question, word for word, so a yes always refers to what was just said."""
        if state.paused:
            return self.say("ask_recording")
        if state.stage == "slot" and state.slot:
            words = self.slot_words(dt.datetime.fromisoformat(state.slot))
            return self.say("ask_slot").replace("{slot}", words)
        if state.stage == "refusal":
            return self.say("ask_refusal")
        if state.pending == "decides":
            return self.copy["personas"][self.persona]
        return self.say(f"ask_{state.pending}")

    def is_bookable(self, slot: dt.datetime, now: dt.datetime) -> bool:
        rules = self.copy["slots"]
        opening, closing = dt.time(rules["opening_hour"]), dt.time(rules["closing_hour"])
        return (
            slot.weekday() < 5
            and slot.strftime("%m-%d") not in rules["closed_days"]
            and slot.date() > now.date()
            and opening <= slot.time() < closing
        )

    def next_slot(self, now: dt.datetime, after: dt.datetime | None = None) -> dt.datetime:
        """The next free time in the invented calendar, on a new day after a rejected one."""
        first = now.date() + dt.timedelta(self.copy["slots"]["first_after_days"])
        day = max(first, after.date() + dt.timedelta(1)) if after else first
        hours = self.copy["slots"]["hours"]
        hour = hours[1] if after and after.hour < hours[1] else hours[0]
        for offset in range(30):
            slot = dt.datetime.combine(
                day + dt.timedelta(offset), dt.time(hour), ZoneInfo(self.time_zone)
            )
            if self.is_bookable(slot, now):
                return slot
        raise ValueError("The calendar settings leave no free day.")


def _end(state: State, script: Script, outcome: str) -> str:
    state.stage, state.outcome = "ended", outcome
    words = ""
    if outcome == "booked" and state.slot:
        words = script.slot_words(dt.datetime.fromisoformat(state.slot))
    else:
        state.slot = None
    return script.copy["end"][outcome].replace("{slot}", words)


def begin(state: State, script: Script) -> str:
    """The first words after consent was given."""
    return f"{script.say('intro')} {script.ask(state)}"


def stop(state: State, script: Script, outcome: str) -> str:
    """End from outside: no consent, or the button."""
    return _end(state, script, outcome)


def _missed(state: State, script: Script, reason: str) -> str:
    """Nothing usable was said. Ask again, but not forever."""
    state.misses += 1
    if state.misses >= MAX_MISSES:
        if state.paused:
            return _end(state, script, "consent_withdrawn")
        return _end(state, script, "not_understood")
    return f"{script.say(reason)} {script.ask(state)}"


def _learn(state: State, text: str, meant: Understanding) -> tuple[bool, bool]:
    """Take over stated facts. Returns whether something is new and whether it corrects."""
    before = (state.attendance, state.lunch, state.decides)
    pending = state.pending if state.stage == "questions" else None
    numbers = german.people_mentioned(text)
    if meant.attendance in numbers and ("answer" in meant.intents or pending == "attendance"):
        state.attendance = meant.attendance
    elif pending == "attendance" and len(numbers) == 1:
        state.attendance = next(iter(numbers))
    if "has_canteen" in meant.intents:
        state.lunch = "canteen"
    elif meant.lunch and "answer" in meant.intents and (pending == "lunch" or state.lunch):
        state.lunch = meant.lunch
    if pending == "decides" and meant.intents & HARMLESS:
        denied = meant.decides in ("no", "shared") and not german.confirms(text)
        state.decides = "yes" if german.is_clear_yes(text) and not denied else meant.decides
    after = (state.attendance, state.lunch, state.decides)
    changed = any(old is not None and old != new for old, new in zip(before, after, strict=True))
    return before != after, changed


def _acknowledge(state: State, script: Script, meant: Understanding) -> list[str]:
    """Answer objections and questions. A repeated objection gets a shorter answer."""
    parts = []
    for intent, name in (("has_canteen", "canteen"), ("too_expensive", "price")):
        if intent in meant.intents:
            state.objections[name] = state.objections.get(name, 0) + 1
            parts.append(script.say(name if state.objections[name] == 1 else f"{name}_again"))
    if "asks_price" in meant.intents and "too_expensive" not in meant.intents:
        parts.append(script.say("asks_price"))
    if "asks_identity" in meant.intents:
        parts.append(script.say("asks_identity"))
    if "asks_other" in meant.intents:
        state.open_questions += 1
        parts.append(script.say("asks_other"))
    return parts


def _propose(state: State, script: Script, slot: dt.datetime) -> None:
    state.stage, state.slot = "slot", slot.isoformat()
    state.proposals += 1
    state.misses = 0
    state.unanswered["slot"] = 0


def _answer_slot(
    state: State, script: Script, text: str, meant: Understanding, now: dt.datetime
) -> str:
    """Only a clear yes to exactly the time just repeated books it."""
    _, corrected = _learn(state, text, meant)
    current = dt.datetime.fromisoformat(str(state.slot)).astimezone(ZoneInfo(script.time_zone))
    wish = german.read_time(text, current, now.date())
    named = wish.moment
    if "wrong_contact" in meant.intents:
        return _end(state, script, "wrong_contact")
    if named and named != current:
        # "Would three o'clock work?" is a wish for another time, not an open question.
        meant = replace(meant, intents=meant.intents - {"asks_other"})
    vague = wish.unclear or wish.leftover or (named is None and german.leaves_time_open(text))
    agrees = german.confirms(text) and meant.intents <= HARMLESS and not vague
    if agrees and named in (None, current) and script.is_bookable(current, now):
        return _end(state, script, "booked")
    parts = _acknowledge(state, script, meant)
    if corrected:
        parts.append(script.say("corrected"))
    if wish.unclear:
        return " ".join([*parts, _missed(state, script, "unclear_date")])
    if named and named != current:
        wanted, reason = named, "other_slot"
        if not script.is_bookable(named, now):
            wanted, reason = script.next_slot(now, current), "slot_unavailable"
    elif not script.is_bookable(current, now):
        wanted, reason = script.next_slot(now, current), "slot_unavailable"
    elif "decline_slot" in meant.intents or (german.is_no(text) and not parts):
        wanted, reason = script.next_slot(now, current), "other_slot"
    elif parts:
        state.unanswered["slot"] = state.unanswered.get("slot", 0) + 1
        if state.unanswered["slot"] >= MAX_REPEATS:
            return _end(state, script, "no_slot")
        return " ".join([*parts, script.ask(state)])
    else:
        return _missed(state, script, "unclear")
    if state.proposals >= script.copy["slots"]["proposals"]:
        return _end(state, script, "no_slot")
    _propose(state, script, wanted)
    return " ".join([*parts, script.say(reason), script.ask(state)])


def _answer_question(
    state: State, script: Script, text: str, meant: Understanding, now: dt.datetime
) -> str:
    asked = state.pending
    learned, corrected = _learn(state, text, meant)
    if state.decides == "no" or "wrong_contact" in meant.intents:
        return _end(state, script, "wrong_contact")
    parts = _acknowledge(state, script, meant)
    if not learned and not parts:
        reply = _missed(state, script, "unclear")
        if state.stage == "ended":
            return reply
        parts = [script.say("unclear")]
    elif not parts:
        parts = [script.say("corrected" if corrected else "thanks")]
    if asked and asked == state.pending and not learned:
        state.unanswered[asked] = state.unanswered.get(asked, 0) + 1
    if not state.pending:
        parts.append(script.say("propose"))
        _propose(state, script, script.next_slot(now))
    return " ".join([*parts, script.ask(state)])


def respond(
    state: State, script: Script, text: str, meant: Understanding | None, now: dt.datetime
) -> str:
    """One turn: update the state and return the reply. None means the model failed."""
    if state.stage == "ended":
        return state.last_reply
    now = now.astimezone(ZoneInfo(script.time_zone))
    if german.withdraws_recording(text) or (meant and "withdraw_consent" in meant.intents):
        return _end(state, script, "consent_withdrawn")
    if state.paused and text.strip():
        if not german.agrees_to_recording(text):
            return _end(state, script, "consent_withdrawn")
        state.paused = False
        return f"{script.say('recording_goes_on')} {script.ask(state)}"
    if german.is_refusal(text):
        # Whoever leaves and also doubts the recording has not agreed to keeping it.
        unsure = german.doubts_recording(text)
        return _end(state, script, "consent_withdrawn" if unsure else "refused")
    if german.doubts_recording(text):
        state.paused = True
        return script.ask(state)
    if not text.strip():
        return _missed(state, script, "unclear")
    if state.stage == "refusal":
        # Ending is always safe, so only a clear wish to go on continues the call.
        lost = meant is None and not german.is_no(text)
        if lost or german.is_clear_yes(text) or (meant and "refuse" in meant.intents):
            return _end(state, script, "refused")
        state.stage = "slot" if state.slot else "questions"
        if german.is_no(text) and not (meant and "wrong_contact" in meant.intents):
            return f"{script.say('thanks')} {script.ask(state)}"
    if meant is None:
        state.errors += 1
        return _missed(state, script, "technical")
    if "refuse" in meant.intents:
        state.stage = "refusal"
        return script.ask(state)
    if meant.intents != {"unclear"} and state.stage != "slot":
        state.misses = 0  # At the appointment only a new proposal starts the count again.
    if state.stage == "slot":
        return _answer_slot(state, script, text, meant, now)
    return _answer_question(state, script, text, meant, now)


def needs_model(text: str) -> bool:
    """Refusal, silence and anything about the recording are decided without the model."""
    decided = german.is_refusal, german.withdraws_recording, german.doubts_recording
    return bool(text.strip()) and not any(rule(text) for rule in decided)
