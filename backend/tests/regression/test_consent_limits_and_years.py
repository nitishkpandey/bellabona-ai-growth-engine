"""Findings of the review of 29 December 2026: what a yes, a time and a number really say."""

import datetime as dt
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from engines.outreach_engine import english, german, voice
from outreach.models import SimulatedBooking
from outreach.voice_audio import start as answer_on_the_page
from outreach.voice_audio import turn as speak
from tests.integration.test_voice_calls import private_folder, slot_of, talk  # noqa: F401
from tests.integration.test_voice_page import (  # noqa: F401
    call,
    files,
    recording,
    send,
    speech_tools,
    url,
)

RULES = {"de": german, "en": english}
PROPOSED = dt.datetime(2027, 1, 12, 10, tzinfo=ZoneInfo("Europe/Berlin"))  # A Tuesday.


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Yes, just a second."),
        ("en", "Yes, one second please."),
        ("en", "Sure, half a minute."),
        ("en", "Yeah, hold on."),
        ("en", "Okay, yes, give me a moment."),
        ("de", "Ja, Moment bitte."),
        ("de", "Ja, eine Sekunde noch."),
        ("de", "Ja, einen Augenblick."),
        ("de", "Ja, warten Sie kurz."),
    ],
)
def test_whoever_asks_to_wait_has_not_agreed(language, text):
    rules = RULES[language]
    assert rules.asks_to_wait(text)
    assert not rules.agrees_to_recording(text)
    assert not rules.confirms(text)


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Yes, that is fine."),
        ("en", "Yes, the second of March works."),
        ("en", "Yes, you may go on recording."),
        ("en", "That's not a problem, you can record this."),
        ("en", "I have nothing against the recording."),
        ("en", "Yes, I agree."),
        ("en", "I agree."),
        ("de", "Ich stimme zu."),
        ("de", "Ich habe nichts gegen die Aufnahme einzuwenden."),
        ("de", "Ja, damit bin ich einverstanden."),
        ("de", "Ja, gerne."),
        ("de", "Ich habe nichts gegen die Aufnahme."),
        ("de", "Gegen die Aufzeichnung habe ich nichts einzuwenden."),
    ],
)
def test_a_clear_yes_stays_one(language, text):
    rules = RULES[language]
    assert not rules.asks_to_wait(text)
    assert not rules.withdraws_recording(text)
    assert not rules.doubts_recording(text)
    if "March" not in text:
        assert rules.agrees_to_recording(text)


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "No, please stop recording."),
        ("en", "I do have something against the recording, so please don't."),
        ("en", "It is not a problem if you stop recording."),
        ("de", "Nein, bitte nicht aufnehmen."),
        ("de", "Ich habe etwas gegen die Aufnahme."),
        ("de", "Ich habe nichts gegen Sie, aber bitte nicht aufnehmen."),
        ("de", "Ich habe nichts gegen ein Ende der Aufnahme."),
    ],
)
def test_an_objection_stays_one(language, text):
    rules = RULES[language]
    assert not rules.agrees_to_recording(text)
    assert rules.withdraws_recording(text) or rules.doubts_recording(text)


@pytest.mark.parametrize(
    "language, text, only",
    [
        ("en", "Yeah, just a moment, I'm closing the door.", True),
        ("en", "Yes, could you wait a minute?", True),
        ("en", "Hold on, no.", False),
        ("en", "One moment, please stop it.", False),
        ("de", "Ja, einen kleinen Moment noch.", True),
        ("de", "Ja, ich brauche kurz eine Minute.", True),
        ("de", "Moment, nein, bitte nicht.", False),
        ("de", "Warten Sie, das will ich nicht.", False),
        ("de", "Moment, hören Sie auf.", False),
        ("de", "Moment, machen Sie das aus.", False),
        ("de", "Warten Sie, lassen Sie das.", False),
        ("en", "Hold on, turn it off.", False),
        ("en", "Wait, leave it.", False),
    ],
)
def test_a_no_inside_a_request_to_wait_is_heard(language, text, only):
    rules = RULES[language]
    assert not rules.agrees_to_recording(text)
    assert rules.asks_to_wait(text)
    assert rules.refuses_recording(text) is not only


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Yes, I have a meeting."),
        ("en", "Yes, I have a call."),
        ("de", "Ja, ich habe ein Gespräch."),
        ("de", "Ja, ich habe um zehn einen Termin."),
    ],
)
def test_a_yes_about_something_else_is_no_permission(language, text):
    assert not RULES[language].agrees_to_recording(text)


def test_being_interested_in_more_than_the_price_is_no_refusal():
    assert not english.is_refusal("We're not only interested in price.")
    assert not german.is_refusal("Wir sind nicht nur interessiert, wir brauchen es dringend.")
    assert english.is_refusal("We're not interested.")
    assert english.is_refusal("We are just not really interested.")


@pytest.mark.parametrize(
    "language, text",
    [
        ("de", "Ja, bis zehn Uhr geht es."),
        ("de", "Ja, ab zehn Uhr passt es."),
        ("de", "Ja, bis Dienstag geht es."),
        ("de", "Ja, bis Dienstag ist gut."),
        ("de", "Ja, bis Dienstag, zehn Uhr, geht es."),
        ("de", "Ja, das geht bis um zehn."),
        ("de", "Ja, bis Dienstag."),
        ("de", "Ich kann nur vor elf Uhr."),
        ("de", "Spätestens um elf Uhr."),
        ("en", "Yes, until ten o'clock works."),
        ("en", "We are free after 11 a.m."),
        ("en", "Any time before eleven o'clock."),
        ("en", "Yes, up to 10 a.m. is fine."),
    ],
)
def test_a_limit_names_no_exact_time(language, text):
    assert RULES[language].read_time(text, PROPOSED, dt.date(2027, 1, 8)).unclear


@pytest.mark.parametrize(
    "language, text",
    [
        ("de", "Ja, Dienstag um zehn Uhr passt."),
        ("de", "Ja, dann bis Dienstag um zehn Uhr."),
        ("de", "Ja, das passt, bis Dienstag um zehn Uhr!"),
        ("en", "Yes, Tuesday at ten o'clock works."),
    ],
)
def test_the_exact_time_still_confirms(language, text):
    rules = RULES[language]
    wish = rules.read_time(text, PROPOSED, dt.date(2027, 1, 8))
    assert rules.confirms(text)
    assert (wish.moment, wish.unclear, wish.leftover) == (PROPOSED, False, False)


@pytest.mark.parametrize(
    "language, text, people",
    [
        ("de", "Wir sind 2019 eingezogen.", set()),
        ("de", "Eingezogen sind wir 2019.", set()),
        ("de", "2021 haben wir das Büro gewechselt, jetzt sind wir 80.", {80}),
        ("de", "2019 sind 45 Leute eingezogen.", {45}),
        ("de", "Rund 2000 Leute.", {2000}),
        ("de", "Es sind so um die 2000.", {2000}),
        ("de", "Wir sind 2.019 im Büro.", {2019}),
        ("de", "2000.", {2000}),
        ("de", "Wir haben ungefähr 2000.", {2000}),
        ("de", "2019, da sind wir eingezogen.", set()),
        ("de", "Wir haben 2019 viele Mitarbeiter eingestellt.", set()),
        ("en", "We have about 2000.", {2000}),
        ("en", "2019, that's when we moved in.", set()),
        ("en", "We hired 2019 many employees.", set()),
        ("en", "We've been here from 2016 on.", set()),
        ("en", "2018 was when we moved.", set()),
        ("en", "About 2000 people.", {2000}),
        ("en", "We are around 2000 here.", {2000}),
        ("en", "Since the move 2021 we are 70.", {70}),
    ],
)
def test_a_year_is_no_headcount(language, text, people):
    assert RULES[language].people_mentioned(text) == people


@pytest.mark.django_db
def test_an_interruption_is_asked_again_and_the_yes_after_it_counts(talk):  # noqa: F811
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    talk.say("Wird das hier aufgezeichnet?", None)
    assert talk.call.state["paused"]
    assert "Darf ich weiter aufzeichnen?" in talk.say("Ja, eine Sekunde bitte.", None)
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", True)
    talk.say("Ja, gerne.", None)
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", False)
    assert folder.exists()


@pytest.mark.django_db
def test_waiting_for_ever_is_no_yes(talk):  # noqa: F811
    talk.agree()
    talk.say("Wird das hier aufgezeichnet?", None)
    for _ in range(3):
        talk.say("Ja, Moment.", None)
    assert talk.call.outcome == "consent_withdrawn"


@pytest.mark.django_db
def test_a_limit_books_nothing_and_asks_again(talk):  # noqa: F811
    talk.reach_proposal()
    slot = slot_of(talk)
    hour = timezone.localtime(slot).hour
    reply = talk.say(f"Ja, bis {hour} Uhr geht es.", "confirm")
    assert "Passt Ihnen genau dieser Termin?" in reply
    assert talk.call.outcome == "open" and slot_of(talk) == slot
    assert not SimulatedBooking.objects.exists()


def age(call, **ago):  # noqa: F811
    call.consent_at = timezone.now() - timedelta(**ago)
    call.save()


@pytest.mark.django_db
def test_a_call_left_open_needs_a_new_yes_before_anything_is_heard(
    admin_client,
    call,  # noqa: F811
    speech_tools,  # noqa: F811
):
    answer_on_the_page(call, True)
    speak(call, 1, recording())
    call.refresh_from_db()
    said = call.state["last_reply"]
    age(call, days=3)
    speech_tools["requests"].clear()
    page = admin_client.get(url(call, "talk")).content.decode()
    assert 'id="agree"' in page and 'id="resume"' not in page
    assert send(admin_client, call, 2).status_code == 403
    assert speech_tools["requests"] == []  # Not even listened to.
    with pytest.raises(voice.CallProblem):
        voice.take_turn(call, 2, "Rund neunzig.")
    again = admin_client.post(url(call, "consent"), {"agreed": "yes"}).json()
    assert not again["ended"] and again["turn"] == 1
    assert again["text"] in said or again["text"].split("?")[0] in said
    assert send(admin_client, call, 2).status_code == 200
    call.refresh_from_db()
    assert call.state["turn"] == 2 and call.state["attendance"] == 90
    assert "turn-001-b.wav" in files(call)


@pytest.mark.django_db
def test_a_no_to_the_new_question_deletes_the_old_recording(admin_client, call):  # noqa: F811
    answer_on_the_page(call, True)
    speak(call, 1, recording())
    age(call, hours=2)
    assert admin_client.post(url(call, "consent"), {"agreed": "no"}).json()["ended"]
    call.refresh_from_db()
    assert call.outcome == "consent_withdrawn"
    assert not voice.recording_folder(call).exists()


@pytest.mark.django_db
def test_a_second_no_completes_a_deletion_that_failed(call, monkeypatch):  # noqa: F811
    answer_on_the_page(call, True)
    speak(call, 1, recording())
    age(call, hours=2)
    with monkeypatch.context() as broken:

        def refused(_):
            raise PermissionError("The folder is locked.")

        broken.setattr(voice.shutil, "rmtree", refused)
        with pytest.raises(PermissionError):
            answer_on_the_page(call, False)
    assert voice.recording_folder(call).exists()
    answer_on_the_page(call, False)
    assert not voice.recording_folder(call).exists()


@pytest.mark.django_db
def test_a_short_break_needs_no_new_yes(admin_client, call):  # noqa: F811
    answer_on_the_page(call, True)
    age(call, minutes=20)
    assert 'id="resume"' in admin_client.get(url(call, "talk")).content.decode()
    assert send(admin_client, call, 1).status_code == 200
