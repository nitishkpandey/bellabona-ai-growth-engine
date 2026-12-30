"""What the simulated call asks and how it answers. No audio, no model calls, and nothing is saved.

The model's reading of a statement helps to choose a reply. Refusal, consent, the confirmed
appointment and the outcome follow fixed rules, so a wrong reading can never create a booking.
"""

import datetime as dt
from dataclasses import asdict, dataclass, field, replace
from types import ModuleType
from zoneinfo import ZoneInfo

from . import english, german
from .booking import Calendar
from .understanding import Understanding

QUESTIONS = ("attendance", "lunch", "decides")
MAX_TRIES = 3  # Then a question stays open and the call goes on.
MAX_MISSES = 3
MAX_REPEATS = 5  # How often the same appointment may be asked for again.
RULES = {"de": german, "en": english}  # How each language is read. The flow is the same.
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
    language: str = "de"

    @property
    def rules(self) -> ModuleType:
        return RULES[self.language]

    def price(self) -> str:
        return self.rules.price_words(self.offer["min_cents"], self.offer["max_cents"])

    @property
    def calendar(self) -> Calendar:
        return Calendar(self.copy["slots"], self.time_zone, self.rules.slot_words)

    def say(self, name: str) -> str:
        return self.copy["say"][name].replace("{price}", self.price())

    def ask(self, state: State) -> str:
        """The next open question, word for word, so a yes always refers to what was just said."""
        if state.paused:
            return self.say("ask_recording")
        if state.stage == "slot" and state.slot:
            words = self.calendar.words(dt.datetime.fromisoformat(state.slot))
            return self.say("ask_slot").replace("{slot}", words)
        if state.stage == "refusal":
            return self.say("ask_refusal")
        if state.pending == "decides":
            return self.copy["personas"][self.persona]
        return self.say(f"ask_{state.pending}")


def _end(state: State, script: Script, outcome: str) -> str:
    state.stage, state.outcome = "ended", outcome
    words = ""
    if outcome == "booked" and state.slot:
        words = script.calendar.words(dt.datetime.fromisoformat(state.slot))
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


def _asked_about_recording(state: State, script: Script, text: str, *, heard_yes: bool) -> str:
    """A full yes goes on, a no deletes, and anything between them is asked again."""
    if script.rules.refuses_recording(text):
        return _end(state, script, "consent_withdrawn")
    if not heard_yes:
        return _missed(state, script, "unclear")
    state.paused, state.misses = False, 0
    return f"{script.say('recording_goes_on')} {script.ask(state)}"


def _stay(state: State, script: Script) -> str:
    """ "Please don't hang up": the call goes on with the same question."""
    return f"{script.say('go_on')} {script.ask(state)}"


def _learn(state: State, rules: ModuleType, text: str, meant: Understanding) -> tuple[bool, bool]:
    """Take over stated facts. Returns whether something is new and whether it corrects."""
    before = (state.attendance, state.lunch, state.decides)
    pending = state.pending if state.stage == "questions" else None
    numbers = rules.people_mentioned(text)
    if meant.attendance in numbers and ("answer" in meant.intents or pending == "attendance"):
        state.attendance = meant.attendance
    elif pending == "attendance" and len(numbers) == 1:
        state.attendance = next(iter(numbers))
    if "has_canteen" in meant.intents:
        state.lunch = "canteen"
    elif meant.lunch and "answer" in meant.intents and (pending == "lunch" or state.lunch):
        state.lunch = meant.lunch
    if pending == "decides" and meant.intents & HARMLESS:
        denied = meant.decides in ("no", "shared") and not rules.confirms(text)
        state.decides = "yes" if rules.is_clear_yes(text) and not denied else meant.decides
    after = (state.attendance, state.lunch, state.decides)
    changed = any(old is not None and old != new for old, new in zip(before, after, strict=True))
    return before != after, changed


def _only_an_answer(meant: Understanding, text: str, rules: ModuleType) -> Understanding:
    """The model takes some plain statements about today's lunch for questions."""
    if not meant.lunch or rules.may_ask(text):
        return meant
    return replace(meant, intents=meant.intents - {"asks_other", "asks_price"} | {"answer"})


def _without_canteen(meant: Understanding) -> Understanding:
    """The model takes "we have no canteen any more" for a canteen."""
    lunch = "nothing" if meant.lunch in (None, "canteen") else meant.lunch
    return replace(meant, intents=meant.intents - {"has_canteen"} | {"answer"}, lunch=lunch)


def _own_food(meant: Understanding) -> Understanding:
    """The model takes "everybody brings their own lunch" for a canteen."""
    return replace(meant, intents=meant.intents - {"has_canteen"} | {"answer"}, lunch="own_food")


def _asks_offer(meant: Understanding, beside: str) -> Understanding:
    """The model has no category for "What do you do?" and may even take it for a wrong contact."""
    misread = {"asks_other", "asks_identity", "unclear"}
    if not beside:
        misread |= {"wrong_contact", "refuse", "confirm"}
    return replace(meant, intents=meant.intents - misread | {"asks_offer"})


def _just_a_question(meant: Understanding) -> Understanding:
    """The model took "How long is the contract?" for a wrong contact, which ends the call."""
    intents = meant.intents - {"wrong_contact"}
    if not any(intent.startswith("asks_") for intent in intents):
        intents |= {"asks_other"}
    return replace(meant, intents=intents, decides=None)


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
    if "asks_offer" in meant.intents:
        parts.append(script.say("asks_offer"))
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
    _, corrected = _learn(state, script.rules, text, meant)
    current = dt.datetime.fromisoformat(str(state.slot)).astimezone(ZoneInfo(script.time_zone))
    wish = script.rules.read_time(text, current, now.date())
    named = wish.moment
    if "wrong_contact" in meant.intents:
        return _end(state, script, "wrong_contact")
    if named and named != current:
        # "Would three o'clock work?" is a wish for another time, not an open question.
        meant = replace(meant, intents=meant.intents - {"asks_other"})
    vague = wish.unclear or wish.leftover or (named is None and script.rules.leaves_time_open(text))
    agrees = script.rules.confirms(text) and meant.intents <= HARMLESS and not vague
    if agrees and named in (None, current) and script.calendar.is_bookable(current, now):
        return _end(state, script, "booked")
    parts = _acknowledge(state, script, meant)
    if corrected:
        parts.append(script.say("corrected"))
    if wish.unclear:
        return " ".join([*parts, _missed(state, script, "unclear_date")])
    if named and named != current:
        wanted, reason = named, "other_slot"
        if not script.calendar.is_bookable(named, now):
            wanted, reason = script.calendar.next_slot(now, current), "slot_unavailable"
    elif not script.calendar.is_bookable(current, now):
        wanted, reason = script.calendar.next_slot(now, current), "slot_unavailable"
    elif "decline_slot" in meant.intents or (script.rules.is_no(text) and not parts):
        wanted, reason = script.calendar.next_slot(now, current), "other_slot"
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
    learned, corrected = _learn(state, script.rules, text, meant)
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
        _propose(state, script, script.calendar.next_slot(now))
    return " ".join([*parts, script.ask(state)])


def respond(
    state: State, script: Script, text: str, meant: Understanding | None, now: dt.datetime
) -> str:
    """One turn: update the state and return the reply. None means the model failed."""
    if state.stage == "ended":
        return state.last_reply
    now = now.astimezone(ZoneInfo(script.time_zone))
    withdrawn = bool(meant) and "withdraw_consent" in meant.intents
    # Deleting cannot be undone, so the model's reading alone only leads to a question.
    if script.rules.withdraws_recording(text) or (
        withdrawn and script.rules.refuses_recording(text)
    ):
        return _end(state, script, "consent_withdrawn")
    # Judged before the wish to stay is cut out, because that may take the reason with it.
    unsure = script.rules.doubts_recording(text)
    rest = script.rules.after_wish_to_stay(text)
    if rest is not None:
        if state.stage == "refusal":
            state.stage = "slot" if state.slot else "questions"
        if not rest:
            return _missed(state, script, "go_on") if state.paused else _stay(state, script)
        if state.paused:  # The yes in "Yes, please stay on the line" is about the call.
            return _asked_about_recording(state, script, rest, heard_yes=False)
        text = rest
        # "Don't hang up and stop recording" may mean neither or only the first, so it is asked.
        unsure = unsure or any(
            rule(rest) for rule in (script.rules.withdraws_recording, script.rules.doubts_recording)
        )
        meant = meant and replace(meant, intents=meant.intents - {"refuse"} | {"unclear"})
    if state.paused and text.strip():
        return _asked_about_recording(
            state, script, text, heard_yes=script.rules.agrees_to_recording(text)
        )
    if script.rules.is_refusal(text):
        # Whoever leaves and also doubts the recording has not agreed to keeping it.
        return _end(state, script, "consent_withdrawn" if unsure else "refused")
    guessed = withdrawn and not script.rules.agrees_to_recording(text)
    if guessed or unsure:
        state.paused, state.misses = True, 0  # Earlier misunderstandings are not about this.
        return script.ask(state)
    if not text.strip():
        return _missed(state, script, "unclear")
    if meant and script.rules.has_no_canteen(text):
        meant = _without_canteen(meant)
    if meant and "has_canteen" in meant.intents and script.rules.brings_own_food(text):
        meant = _own_food(meant)
    beside = script.rules.beside_offer_question(text)
    if meant and beside is not None:
        meant = _asks_offer(meant, beside)
    if meant and ("wrong_contact" in meant.intents or meant.decides == "no"):
        meant = _just_a_question(meant) if script.rules.only_asks(text) else meant
    if state.stage == "refusal":
        # Ending is always safe, so only a clear wish to go on continues the call.
        lost = meant is None and not script.rules.is_no(text)
        if lost or script.rules.is_clear_yes(text) or (meant and "refuse" in meant.intents):
            return _end(state, script, "refused")
        state.stage = "slot" if state.slot else "questions"
        if script.rules.is_no(text) and not (meant and "wrong_contact" in meant.intents):
            return f"{script.say('thanks')} {script.ask(state)}"
    if meant is None:
        state.errors += 1
        return _missed(state, script, "technical")
    if "refuse" in meant.intents:
        state.stage = "refusal"
        return script.ask(state)
    if meant.intents & {"asks_other", "asks_price"}:
        meant = _only_an_answer(meant, text, script.rules)
    if meant.intents != {"unclear"} and state.stage != "slot":
        state.misses = 0  # At the appointment only a new proposal starts the count again.
    if state.stage == "slot":
        return _answer_slot(state, script, text, meant, now)
    return _answer_question(state, script, text, meant, now)


def needs_model(text: str, script: Script) -> bool:
    """Refusal, silence and anything about the recording are decided without the model."""
    rules = script.rules
    decided = rules.is_refusal, rules.withdraws_recording, rules.doubts_recording
    if not text.strip() or rules.after_wish_to_stay(text) == "":
        return False
    return not any(rule(text) for rule in decided)
