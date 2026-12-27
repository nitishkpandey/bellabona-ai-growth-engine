"""Connect speech with the call: listen, answer, speak, and keep one private recording."""

import logging
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import calls, speech
from .models import VoiceCall

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SpokenReply:
    reply: calls.Reply
    heard: str
    sound: bytes | None
    seconds: dict[str, float]


def disclosure(call: VoiceCall) -> tuple[str, bytes | None]:
    """The text before consent. Nothing is stored for it."""
    text = calls.read_script(call).copy["disclosure"]
    return text, _speak(text, None)


def _speak(text: str, keep_as: Path | None) -> bytes | None:
    """A reply without sound is still shown on the page, so a failure here ends nothing."""
    try:
        if keep_as:
            speech.say(text, keep_as)
            return keep_as.read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            speech.say(text, Path(folder) / "reply.wav")
            return (Path(folder) / "reply.wav").read_bytes()
    except speech.SpeechProblem:
        return None


def _finish(call: VoiceCall) -> None:
    """Join the turns into one file and remove the pieces."""
    folder = calls.recording_folder(call)
    pieces = sorted(folder.glob("turn-*.wav"))
    if pieces:
        try:
            speech.join(pieces, folder / "call.wav")
        except speech.SpeechProblem:
            logger.warning("Call %s was saved, but its recording stays in pieces.", call.pk)
            return
        for piece in pieces:
            piece.unlink()


def _answer(call: VoiceCall, reply: calls.Reply, heard: str, seconds: dict) -> SpokenReply:
    """Speak the reply. Only a call with consent that still stands has a folder."""
    folder = calls.recording_folder(call)
    keep = folder.exists() and not reply.repeated
    started = time.monotonic()
    sound = _speak(reply.text, folder / f"turn-{reply.turn:03}-b.wav" if keep else None)
    seconds["speak"] = round(time.monotonic() - started, 2)
    if keep:
        entry = {"turn": reply.turn, "prospect": heard, "assistant": reply.text}
        calls.add_transcript(call, {**entry, "seconds": seconds})
        if reply.ended:
            _finish(call)
    return SpokenReply(reply, heard, sound, seconds)


def start(call: VoiceCall, agreed: bool) -> SpokenReply:
    reply = calls.answer_consent(call, agreed)
    if agreed and not reply.ended and not reply.repeated:
        calls.recording_folder(call).mkdir(parents=True, mode=0o700)
    return _answer(call, reply, "", {})


def turn(call: VoiceCall, number: int, recording: bytes) -> SpokenReply:
    """Raises SpeechProblem before anything changes, so the page can send the turn again."""
    speech.check_recording(recording)
    call.refresh_from_db()
    folder = calls.recording_folder(call)
    if not call.consent_at:
        raise calls.CallProblem("There is no consent for this call.")
    if call.ended_at or number <= call.state["turn"] or not folder.exists():
        return _answer(call, calls.take_turn(call, number, ""), "", {})
    if number != call.state["turn"] + 1:
        # Refused before anything is saved or heard. take_turn checks again under the lock.
        raise calls.CallProblem("This turn does not follow the last one.")
    path = folder / f"turn-{number:03}-a.wav"
    path.write_bytes(recording)
    path.chmod(0o600)
    started = time.monotonic()
    heard = speech.hear(path)
    listened = time.monotonic()
    reply = calls.take_turn(call, number, heard)
    seconds = {
        "listen": round(listened - started, 2),
        "understand": round(time.monotonic() - listened, 2),
    }
    return _answer(call, reply, heard, seconds)


def stop(call: VoiceCall) -> SpokenReply:
    already = call.ended_at is not None
    reply = calls.stop_call(call)
    if already:
        return SpokenReply(reply, "", None, {})
    return _answer(call, reply, "", {})
