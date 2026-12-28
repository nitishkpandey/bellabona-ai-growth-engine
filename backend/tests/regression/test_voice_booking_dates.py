"""Independent voice acceptance checks. Run under backend/tests/regression."""

from datetime import datetime, timedelta

import pytest

from engines.outreach_engine import voice
from outreach import voice_audio
from outreach.models import SimulatedBooking
from tests.integration.test_voice_calls import Typed
from tests.integration.test_voice_page import recording


@pytest.fixture
def prospect(campaign, monkeypatch, settings, tmp_path):
    settings.VAR_DIR = tmp_path
    return Typed(voice.create_call(campaign, "Testbüro"), monkeypatch)


def test_different_date_same_weekday(prospect):
    prospect.reach_proposal()
    original = datetime.fromisoformat(prospect.slot)
    other = original + timedelta(days=7)
    prospect.say(f"Ja, am {other:%d.%m.} passt es.", "confirm")
    assert not SimulatedBooking.objects.exists()
    assert prospect.slot != original.isoformat()


def test_explicit_different_year(prospect):
    prospect.reach_proposal()
    original = datetime.fromisoformat(prospect.slot)
    prospect.say(f"Ja, am {original:%d.%m.}{original.year + 1} passt es.", "confirm")
    assert not SimulatedBooking.objects.exists()


def test_refusal_question_is_not_booking_question(prospect):
    prospect.reach_proposal()
    prospect.say("Für uns ist das Thema erledigt.", "refuse")
    assert prospect.call.state["stage"] == "refusal"
    prospect.say("Ja, dieser Termin passt.", "confirm")
    assert not SimulatedBooking.objects.exists()


def test_wrong_contact_at_slot(prospect):
    prospect.reach_proposal()
    prospect.say("Sie sprechen mit der falschen Person.", "wrong_contact")
    assert prospect.call.outcome == "wrong_contact"
    assert not SimulatedBooking.objects.exists()


def test_unexpected_turn_is_never_transcribed_or_saved(prospect, monkeypatch):
    prospect.agree()
    folder = voice.recording_folder(prospect.call)
    folder.mkdir(parents=True)
    heard = []
    monkeypatch.setattr(voice_audio.speech, "hear", lambda path: heard.append(path) or "Ja")
    with pytest.raises(voice.CallProblem):
        voice_audio.turn(prospect.call, 7, recording())
    assert (heard, list(folder.iterdir())) == ([], [])


def test_exact_slot_replay_is_safe(prospect):
    prospect.reach_proposal()
    prospect.say("Ja, dieser Termin passt mir.", "confirm")
    prospect.say("Ja.", "confirm", turn=prospect.turn)
    assert SimulatedBooking.objects.get().call_id == prospect.call.pk


def test_withdrawal_clears_recording(prospect):
    prospect.reach_proposal()
    folder = voice.recording_folder(prospect.call)
    folder.mkdir(parents=True)
    (folder / "call.wav").write_bytes(recording())
    prospect.say("Bitte löschen Sie die Aufnahme.", None)
    assert not folder.exists()
    assert prospect.call.outcome == "consent_withdrawn"
    assert not SimulatedBooking.objects.exists()
