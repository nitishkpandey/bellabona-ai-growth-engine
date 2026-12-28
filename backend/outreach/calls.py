"""Run a simulated call against its CRM record: consent, turns, outcome and private files."""

import datetime as dt
import errno
import json
import logging
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from crm.models import Campaign, Company, DataClass, Site
from engines.outreach_engine.personalisation import load_copy

from . import german
from .dialogue import Script, State, begin, needs_model, respond, stop
from .models import SimulatedBooking, VoiceCall
from .understanding import ModelProblem, Understanding, understand

COPY = Path(__file__).parent / "copy" / "voice_de.json"
FROZEN = ("version", "persona", "locale", "offer", "ai", "min_employees_at_site")
NEXT_ACTION = {
    "booked": VoiceCall.NextAction.PREPARE_DEMO,
    "wrong_contact": VoiceCall.NextAction.FIND_CONTACT,
    "no_slot": VoiceCall.NextAction.AGREE_TIME,
    "not_understood": VoiceCall.NextAction.REVIEW,
}
ANSWER_WITHIN = dt.timedelta(hours=1)  # Calls take minutes, so nobody is still talking then.
DELETE_ATTEMPTS = 20
logger = logging.getLogger(__name__)


class CallProblem(Exception):
    """The request does not fit the state of the call."""


@dataclass(frozen=True)
class Reply:
    text: str
    turn: int
    ended: bool
    repeated: bool = False
    keep: bool = True  # False while the recording is paused.


def read_script(call: VoiceCall) -> Script:
    return Script(
        load_copy(COPY), call.settings["persona"], call.settings["offer"], settings.TIME_ZONE
    )


def recording_folder(call: VoiceCall) -> Path:
    return settings.VAR_DIR / "voice" / str(call.session_id)


@transaction.atomic
def create_call(campaign: Campaign, company_name: str) -> VoiceCall:
    """A new invented company with one open call. Real companies are never used."""
    values = campaign.as_settings()
    frozen = {name: values.get(name) for name in FROZEN}
    copy = load_copy(COPY)
    if frozen["locale"] != copy["locale"]:
        raise ValidationError(f"No approved wording for locale {frozen['locale']}.")
    if frozen["persona"] not in copy["personas"]:
        raise ValidationError(f"No approved wording for persona {frozen['persona']}.")
    if not frozen["ai"]:
        raise ValidationError("The campaign has no AI settings.")
    if values["offer"]["currency"] != "EUR":
        raise ValidationError("The wording only covers prices in euros.")
    key = f"voice-{uuid.uuid4().hex[:12]}"
    company = Company.objects.create(
        data_class=DataClass.SYNTHETIC, company_id=key, name=f"{company_name} (simulation)"
    )
    site = Site.objects.create(
        data_class=DataClass.SYNTHETIC,
        site_id=key,
        company=company,
        city=campaign.city,
        search_city=campaign.city,
    )
    return VoiceCall.objects.create(site=site, settings=frozen)


def _summary(state: State, script: Script, minimum: int) -> str:
    """What the CRM keeps: categories and numbers, never the prospect's words."""
    people = "unknown"
    if state.attendance is not None:
        people = f"about {state.attendance}"
        if state.attendance < minimum:
            people += f", below the campaign's {minimum} employees, so company size needs checking"
    objections = ", ".join(sorted(state.objections)) or "none"
    lines = [
        "SIMULATION with an invented prospect. Statements are unverified.",
        f"People on site per day: {people}.",
        f"Lunch today: {(state.lunch or 'unknown').replace('_', ' ')}.",
        f"Decides about lunch: {state.decides or 'unknown'}.",
        f"Objections: {objections}. Open questions: {state.open_questions}.",
    ]
    if state.outcome == "booked" and state.slot:
        words = script.slot_words(dt.datetime.fromisoformat(state.slot))
        lines.append(f"Confirmed, simulated only: {words}.")
    return "\n".join(lines)


def _save(call: VoiceCall, state: State, script: Script) -> None:
    """Write state, outcome, summary, next action and booking together, or nothing."""
    call.state = state.as_json()
    if state.outcome:
        call.outcome, call.ended_at = state.outcome, timezone.now()
        call.next_action = NEXT_ACTION.get(state.outcome, VoiceCall.NextAction.NONE)
        if call.consent_at and state.outcome != "consent_withdrawn":
            call.summary = _summary(state, script, call.settings["min_employees_at_site"])
        else:
            call.summary = "SIMULATION. No consent to record, so nothing was kept."
            call.state = {"stage": "ended", "turn": state.turn, "last_reply": state.last_reply}
    call.save()
    if state.outcome == "booked" and state.slot:
        SimulatedBooking.objects.create(
            call=call,
            starts_at=dt.datetime.fromisoformat(state.slot),
            time_zone=script.time_zone,
        )
    if state.outcome:
        logger.info("Simulated call %s ended: %s", call.pk, state.outcome)


def _locked(call: VoiceCall) -> tuple[VoiceCall, State]:
    call = VoiceCall.objects.select_for_update().get(pk=call.pk)
    return call, State(**call.state)


@transaction.atomic
def answer_consent(call: VoiceCall, agreed: bool) -> Reply:
    """The buttons. Until somebody agreed, no speech is accepted and no file is written."""
    call, state = _locked(call)
    if call.consent_at or state.stage == "ended":
        return Reply(state.last_reply, state.turn, state.stage == "ended", repeated=True)
    script = read_script(call)
    if agreed:
        call.consent_at = timezone.now()
        state.last_reply = begin(state, script)
    else:
        state.last_reply = stop(state, script, "no_consent")
    _save(call, state, script)
    return Reply(state.last_reply, state.turn, state.stage == "ended")


def _read_meaning(state: State, script: Script, text: str, ai: dict) -> Understanding | None:
    if state.paused or not needs_model(text):
        return Understanding(frozenset({"unclear"}))
    try:
        return understand(script.ask(state), text, ai)
    except ModelProblem as problem:
        logger.warning("Voice model problem: %s", problem)  # Never the statement itself.
        return None


def _after_the_end(call: VoiceCall, text: str, meant: Understanding | None) -> Reply:
    """The call is over, perhaps by the button while this was being understood.

    A withdrawal still counts then. Deleting again also completes a deletion that failed before.
    """
    doubt = german.withdraws_recording(text) or german.doubts_recording(text)
    if doubt or (meant and "withdraw_consent" in meant.intents):
        return withdraw(call)
    if call.outcome == "consent_withdrawn":
        delete_recording(call)
    state = State(**call.state)
    return Reply(state.last_reply, state.turn, True, repeated=True)


def withdraw(call: VoiceCall) -> Reply:
    """End the call if it is still open, and delete its recording and any booking.

    It works at any time and can be repeated, so a deletion that failed is completed.
    """
    with transaction.atomic():
        call, state = _locked(call)
        repeated = call.outcome in ("consent_withdrawn", "no_consent")
        if not repeated:
            script = read_script(call)
            outcome = "consent_withdrawn" if call.consent_at else "no_consent"
            state.last_reply = stop(state, script, outcome)
            SimulatedBooking.objects.filter(call=call).delete()
            _save(call, state, script)
    delete_recording(call)
    return Reply(state.last_reply, state.turn, True, repeated)


def take_turn(call: VoiceCall, turn: int, text: str) -> Reply:
    """Answer one statement. The same turn sent twice gets the same reply and changes nothing."""
    call.refresh_from_db()
    state = State(**call.state)
    if not call.consent_at:
        raise CallProblem("There is no consent for this call.")
    if state.stage == "ended":
        return _after_the_end(call, text, None)
    if turn <= state.turn:
        return Reply(state.last_reply, state.turn, state.stage == "ended", repeated=True)
    if turn != state.turn + 1:
        raise CallProblem("This turn does not follow the last one.")
    # The model may take seconds, so the database is not locked meanwhile.
    script = read_script(call)
    meant = _read_meaning(state, script, text, call.settings["ai"])
    with transaction.atomic():
        call, state = _locked(call)
        late = state.stage == "ended"
        if turn != state.turn + 1 and not late:
            return Reply(state.last_reply, state.turn, False, repeated=True)
        paused = state.paused
        if not late:
            state.last_reply = respond(state, script, text, meant, timezone.now())
            state.turn = turn
            _save(call, state, script)
    if late:
        return _after_the_end(call, text, meant)
    if state.outcome == "consent_withdrawn":
        delete_recording(call)
    keep = not (paused or state.paused)
    return Reply(state.last_reply, state.turn, state.stage == "ended", keep=keep)


def stop_call(call: VoiceCall) -> Reply:
    """The stop button. Without an answer about the recording, there is no consent to keep it."""
    with transaction.atomic():
        call, state = _locked(call)
        unanswered = state.paused and state.stage != "ended"
        if state.stage != "ended" and not unanswered:
            script = read_script(call)
            state.last_reply = stop(state, script, "stopped" if call.consent_at else "no_consent")
            _save(call, state, script)
    if unanswered:
        return withdraw(call)
    return Reply(state.last_reply, state.turn, True)


def withdraw_unanswered() -> None:
    """Delete recordings of calls left while the agent was asking whether to go on recording.

    Without a clear yes it promised to delete, also if the browser was simply closed.
    """
    before = timezone.now() - ANSWER_WITHIN
    for call in VoiceCall.objects.filter(ended_at=None, consent_at__lt=before):
        if State(**call.state).paused:
            withdraw(call)


def delete_recording(call: VoiceCall) -> None:
    folder = recording_folder(call)
    for attempt in range(DELETE_ATTEMPTS):  # Another request may add a file meanwhile.
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            if not folder.exists():
                return
        except OSError as problem:
            if problem.errno != errno.ENOTEMPTY or attempt == DELETE_ATTEMPTS - 1:
                raise


def add_transcript(call: VoiceCall, entry: dict) -> None:
    """Statements and timings, only in the private folder of a call with consent."""
    path = recording_folder(call) / "transcript.jsonl"
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        path.chmod(0o600)
    except FileNotFoundError:
        logger.info("Call %s: no transcript, because the recording was deleted.", call.pk)
