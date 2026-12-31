"""Connect speech with the call: listen, answer, speak, and keep one private recording."""

import logging
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from engines.outreach_engine import voice
from integrations.voice import speech

from .models import VoiceCall

logger = logging.getLogger(__name__)
WHOLE_CALL = "call.wav"


def finished_recording(call: VoiceCall) -> Path | None:
    """The file to listen to: only after the call, and only while the consent stands."""
    path = voice.recording_folder(call) / WHOLE_CALL
    return path if call.ended_at and call.may_have_recording and path.is_file() else None


@dataclass(frozen=True)
class SpokenReply:
    reply: voice.Reply
    heard: str
    sound: bytes | None
    seconds: dict[str, float]


def disclosure(call: VoiceCall) -> tuple[str, bytes | None]:
    """The text before consent. Nothing is stored for it."""
    text = voice.read_script(call).copy["disclosure"]
    return text, _speak(call, text, None)


def _speak(call: VoiceCall, text: str, keep_as: Path | None) -> bytes | None:
    """A reply without sound is still shown on the page, so a failure here ends nothing."""
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reply.wav"
            speech.say(text, path, language=voice.language_of(call))
            sound = path.read_bytes()
    except speech.SpeechProblem as problem:
        logger.warning("Call %s: no sound for a reply. %s", call.pk, problem)
        return None
    if keep_as:
        _keep(sound, keep_as)
    return sound


def _keep(sound: bytes, path: Path) -> None:
    """Add a private file, unless the recording was finished or deleted in the meantime."""
    if (path.parent / WHOLE_CALL).exists():
        return
    try:
        path.touch(mode=0o600)
        path.write_bytes(sound)
    except FileNotFoundError:
        logger.info("%s was not kept, because the recording was deleted.", path.name)


def _finish(call: VoiceCall) -> None:
    """Join the turns into one file and remove the pieces."""
    folder = voice.recording_folder(call)
    pieces = sorted(folder.glob("turn-*.wav"))
    if pieces:
        joined = folder / "joined.wav"
        try:
            speech.join(pieces, joined)
            joined.replace(folder / WHOLE_CALL)  # Never offered half-written.
        except speech.SpeechProblem:
            joined.unlink(missing_ok=True)
            logger.warning("Call %s was saved, but its recording stays in pieces.", call.pk)
            return
        except FileNotFoundError:
            logger.info("Call %s: the recording was deleted while it was joined.", call.pk)
            return
        for piece in pieces:
            piece.unlink()


def _answer(
    call: VoiceCall, reply: voice.Reply, heard: str, seconds: dict, part: str = "b"
) -> SpokenReply:
    """Speak the reply. Only a call with consent that still stands has a folder."""
    folder = voice.recording_folder(call)
    keep = folder.exists() and not reply.repeated and reply.keep
    started = time.monotonic()
    sound = _speak(call, reply.text, folder / f"turn-{reply.turn:03}-{part}.wav" if keep else None)
    seconds["speak"] = round(time.monotonic() - started, 2)
    if keep:
        entry = {"turn": reply.turn, "prospect": heard, "assistant": reply.text}
        voice.add_transcript(call, {**entry, "seconds": seconds})
    if reply.ended and not reply.repeated and folder.exists():
        _finish(call)
    return SpokenReply(reply, heard, sound, seconds)


def start(call: VoiceCall, agreed: bool) -> SpokenReply:
    again = call.consent_at is not None
    reply = voice.answer_consent(call, agreed)
    if agreed and not reply.ended and not reply.repeated:
        voice.recording_folder(call).mkdir(parents=True, mode=0o700, exist_ok=again)
        call.refresh_from_db()
        if call.outcome == "consent_withdrawn":  # Deleted before there was a folder to delete.
            voice.delete_recording(call)
    # After a break this follows the answer "b" of the last turn, which stays.
    return _answer(call, reply, "", {}, part="bb" if again else "b")


def _hear(call: VoiceCall, number: int, path: Path, recording: bytes) -> str:
    path.touch(mode=0o600)
    path.write_bytes(recording)
    try:
        return speech.hear(path, language=voice.language_of(call))
    except speech.SpeechProblem as problem:
        logger.warning("Call %s: turn %s was not heard. %s", call.pk, number, problem)
        raise


def turn(call: VoiceCall, number: int, recording: bytes) -> SpokenReply:
    """Raises SpeechProblem before anything changes, so the page can send the turn again."""
    speech.check_recording(recording)
    call.refresh_from_db()
    if not voice.consent_stands(call):
        raise voice.CallProblem("There is no consent for this call.")
    if number <= call.state["turn"] or call.outcome == "consent_withdrawn":
        return _answer(call, voice.take_turn(call, number, ""), "", {})
    if number != call.state["turn"] + 1:
        if call.ended_at:
            return _answer(call, voice.take_turn(call, number, ""), "", {})
        # Refused before anything is saved or heard. take_turn checks again under the lock.
        raise voice.CallProblem("This turn does not follow the last one.")
    # After the stop button this is still heard, because it may be a wish to delete everything.
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as folder:  # A file of its own for each request.
        heard = _hear(call, number, Path(folder) / "statement.wav", recording)
    listened = time.monotonic()
    reply = voice.take_turn(call, number, heard)
    seconds = {
        "listen": round(listened - started, 2),
        "understand": round(time.monotonic() - listened, 2),
    }
    if reply.keep and not reply.repeated and voice.recording_folder(call).exists():
        _keep(recording, voice.recording_folder(call) / f"turn-{number:03}-a.wav")
    return _answer(call, reply, heard, seconds)


def stop(call: VoiceCall, delete: bool = False) -> SpokenReply:
    already = call.ended_at is not None
    reply = voice.withdraw(call) if delete else voice.stop_call(call)
    if already and not delete:
        return SpokenReply(reply, "", None, {})
    return _answer(call, reply, "", {}, part="c")  # After "b", the answer to the last statement.
