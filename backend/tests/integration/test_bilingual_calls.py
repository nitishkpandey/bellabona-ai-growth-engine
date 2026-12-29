"""The same call in English and in German: one flow, two sets of words and rules."""

import json
import re

import pytest
from django.urls import reverse

from engines.outreach_engine import voice
from outreach.models import SimulatedBooking, VoiceCall
from outreach.voice_views import PAGE
from tests.integration.test_voice_calls import Typed
from tests.integration.test_voice_page import (  # noqa: F401
    send,
    speech_tools,
    url,
)

# Each line: English, German, what the model makes of it, and its facts.
FACTS = [
    ("We have ninety employees.", "Wir sind neunzig Leute.", "answer", {"attendance": 90}),
    (
        "We already use a delivery service.",
        "Wir haben schon einen Lieferdienst.",
        "answer",
        {"lunch": "delivery"},
    ),
    ("Yes, that is my job.", "Ja, das bin ich.", "answer", {"decides": "yes"}),
]
LANGUAGES = ("en", "de")


@pytest.fixture(params=LANGUAGES)
def language(request):
    return request.param


@pytest.fixture
def talk(campaign, monkeypatch, language):
    return Typed(voice.create_call(campaign, "Musterwerk", language), monkeypatch)


def pick(language, english, german):
    return english if language == "en" else german


def reach_proposal(talk, language):
    reply = talk.agree()
    for english, german, intents, slots in FACTS:
        reply = talk.say(pick(language, english, german), intents, **slots)
    assert pick(language, "Does exactly this time suit you?", "Passt Ihnen genau") in reply
    return reply


def test_earlier_answers_are_kept_until_the_booking(talk, language):
    reach_proposal(talk, language)
    assert SimulatedBooking.objects.count() == 0
    reply = talk.say(pick(language, "Yes, that works for me.", "Ja, das passt."), "confirm")
    assert pick(language, "only as a simulation", "nur als Simulation") in reply
    assert SimulatedBooking.objects.count() == 1
    assert (talk.call.outcome, talk.call.next_action) == ("booked", "prepare_demo")
    # Staff read English in the CRM. The caller reads the language of the call.
    assert "about 90" in talk.call.summary and "Lunch today: delivery" in talk.call.summary
    shown = voice.spoken_summary(talk.call)
    for part in pick(
        language,
        ("about 90", "Lunch today: delivery", "Confirmed, simulated only"),
        ("etwa 90", "Mittagessen heute: Lieferdienst", "Bestätigt, nur als Simulation"),
    ):
        assert part in shown


def test_both_languages_take_the_same_way(campaign, monkeypatch):
    ends = []
    for language in LANGUAGES:
        talk = Typed(voice.create_call(campaign, "Musterwerk", language), monkeypatch)
        reach_proposal(talk, language)
        ends.append({k: v for k, v in talk.call.state.items() if k != "last_reply"})
    assert ends[0] == ends[1]


def test_both_objections_are_answered_and_noted(talk, language):
    talk.agree()
    canteen = pick(language, "We already have a canteen.", "Wir haben schon eine Kantine.")
    price = pick(language, "That is too expensive.", "Das ist uns zu teuer.")
    reply = talk.say(canteen, "has_canteen")
    assert pick(language, "you already have a canteen", "Sie haben schon eine Kantine") in reply
    reply = talk.say(price, "too_expensive")
    assert pick(language, "7 euros 90 to 10 euros 40", "7 Euro 90 bis 10 Euro 40") in reply
    assert talk.call.outcome == "open"
    talk.say(pick(language, "No thanks.", "Nein danke."), None)
    assert "Objections: canteen, price" in talk.call.summary


@pytest.mark.parametrize("at_the_proposal", [False, True])
def test_please_do_not_hang_up_goes_on_with_the_same_question(talk, language, at_the_proposal):
    if at_the_proposal:
        reach_proposal(talk, language)
    else:
        talk.agree()
    asked = voice.read_script(talk.call).ask(voice.State(**talk.call.state))
    before = talk.asked
    text = pick(language, "Please don't hang up.", "Bitte legen Sie nicht auf.")
    reply = talk.say(text, "refuse")  # Even if the model misreads it.
    assert reply.endswith(asked)
    assert pick(language, "I am still here", "ich bin noch da") in reply
    assert (talk.asked, talk.call.outcome) == (before, "open")


def test_please_do_not_hang_up_takes_back_a_possible_refusal(talk, language):
    talk.agree()
    talk.say(pick(language, "Hm, better leave it.", "Hm, lassen wir das."), "refuse")
    assert talk.call.state["stage"] == "refusal"
    text = pick(
        language,
        "Please don't hang up, we have ninety people.",
        "Legen Sie bitte nicht auf, wir sind neunzig Leute.",
    )
    talk.say(text, "answer refuse", attendance=90)
    assert (talk.call.state["stage"], talk.call.state["attendance"]) == ("questions", 90)


def test_the_microphone_off_ends_the_call_and_deletes_the_recording(talk, language):
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    (folder / "turn.wav").write_bytes(b"x")
    talk.say(pick(language, "Turn the microphone off.", "Machen Sie das Mikrofon aus."), None)
    assert talk.call.outcome == "consent_withdrawn"
    assert not folder.exists()
    nothing = pick(language, "nothing was kept", "wurde nichts behalten")
    assert nothing in voice.spoken_summary(talk.call)


@pytest.mark.parametrize("unclear", [("Okay.", "Okay."), ("I suppose so.", "Meinetwegen.")])
def test_an_unclear_answer_about_the_recording_is_no_consent(talk, language, unclear):
    talk.agree()
    talk.say(pick(language, "Are you recording this?", "Zeichnen Sie das auf?"), None)
    assert talk.call.state["paused"]
    for _ in range(3):  # Asked again twice, and nothing is kept without a yes.
        assert (talk.call.outcome, talk.call.state["paused"]) == ("open", True)
        talk.say(pick(language, *unclear), None)
    assert talk.call.outcome == "consent_withdrawn"


def test_do_not_hang_up_is_no_consent_to_go_on_recording(talk, language):
    talk.agree()
    talk.say(pick(language, "Are you recording this?", "Zeichnen Sie das auf?"), None)
    stay = pick(language, "Please don't hang up.", "Bitte legen Sie nicht auf.")
    reply = talk.say(stay, None)
    assert pick(language, "May I go on recording?", "Darf ich weiter aufzeichnen?") in reply
    assert talk.call.state["paused"]
    talk.say(stay, None)
    talk.say(stay, None)
    assert talk.call.outcome == "consent_withdrawn"


STAY_AND_YES = [("Yes, please stay on the line.", "Ja, bleiben Sie dran.")]


@pytest.mark.parametrize("said", STAY_AND_YES)
def test_a_yes_to_staying_is_no_consent_to_record(talk, language, said):
    talk.agree()
    talk.say(pick(language, "Are you recording this?", "Zeichnen Sie das auf?"), None)
    talk.say(pick(language, *said), None)
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", True)


def test_asking_to_wait_is_no_consent_and_the_question_comes_again(talk, language):
    talk.agree()
    question = talk.say(pick(language, "Are you recording this?", "Zeichnen Sie das auf?"), None)
    reply = talk.say(pick(language, "Sure, hold on.", "Ja, Moment."), None)
    assert reply.endswith(question)
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", True)
    talk.say(pick(language, "No.", "Nein."), None)
    assert talk.call.outcome == "consent_withdrawn"


@pytest.mark.parametrize(
    "said",
    [
        *STAY_AND_YES,
        ("Yes, that is my job.", "Ja, das ist meine Aufgabe."),
        ("Okay.", "Okay."),
        ("Yes, next week.", "Ja, nächste Woche."),
        ("Yes, at half past works.", "Ja, um halb passt es."),
        ("Yes, but I have to check.", "Ja, aber ich muss noch schauen."),
    ],
)
def test_only_a_clear_yes_to_the_exact_time_books(talk, language, said):
    reach_proposal(talk, language)
    talk.say(pick(language, *said), "confirm")
    assert (talk.call.outcome, SimulatedBooking.objects.count()) == ("open", 0)


def test_another_time_is_repeated_before_it_can_be_booked(talk, language):
    reach_proposal(talk, language)
    reply = talk.say(
        pick(language, "Would eleven o'clock work?", "Ginge es um elf Uhr?"), "decline_slot"
    )
    assert pick(language, "at 11 a.m.", "um 11 Uhr") in reply
    assert SimulatedBooking.objects.count() == 0
    talk.say(pick(language, "Yes, that works.", "Ja, das passt."), "confirm")
    assert "T11:00" in talk.slot and SimulatedBooking.objects.count() == 1


def test_a_refusal_leaves_no_follow_up(talk, language):
    talk.agree()
    text = pick(language, "Please don't call me again.", "Rufen Sie bitte nicht mehr an.")
    reply = talk.say(text, None)
    assert pick(language, "not contact you again", "melden uns nicht mehr") in reply
    assert (talk.call.outcome, talk.call.next_action, talk.asked) == ("refused", "none", 0)


def _shape(value):
    """The names and the placeholders, without the words."""
    if isinstance(value, dict):
        return {name: _shape(inner) for name, inner in value.items()}
    return sorted(re.findall(r"\{\w+\}", value)) if isinstance(value, str) else value


def test_both_wordings_are_complete():
    english, german = (json.loads(voice.COPIES[name].read_text()) for name in LANGUAGES)
    assert _shape(english) == _shape(german)
    assert english["slots"] == german["slots"]
    page = json.loads(PAGE.read_text())
    assert _shape(page["en"]) == _shape(page["de"])
    outcomes = {name for name in VoiceCall.Outcome.values if name != "open"}
    assert set(page["en"]["outcomes"]) == outcomes


def start(client, campaign, **values):
    address = reverse("admin:outreach_voicecall_simulate", args=[campaign.pk])
    return client.post(address, values)


def test_the_language_is_chosen_before_the_call(admin_client, campaign, speech_tools):  # noqa: F811
    listed = admin_client.get(reverse("admin:outreach_voicecall_changelist")).content.decode()
    assert 'value="en" checked> English' in listed and 'value="de"> Deutsch' in listed
    admin_client.cookies["lang"] = "de"  # The spoken language starts as that of the page.
    listed = admin_client.get(reverse("admin:outreach_voicecall_changelist")).content.decode()
    assert 'value="en"> English' in listed and 'value="de" checked> Deutsch' in listed
    admin_client.cookies["lang"] = "en"
    page = admin_client.get(start(admin_client, campaign, language="en")["Location"])
    text = page.content.decode()
    assert '<html lang="en">' in text and "Yes, I agree to the recording" in text
    assert not re.search(r"Gespräch|Mikrofon|Aufnahme|Zustimmung", text)
    call = VoiceCall.objects.get()
    assert "not a human" in admin_client.post(url(call, "disclosure")).json()["text"]
    assert send(admin_client, call, 1).json()["error"] == "Nothing is accepted without consent."
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    speech_tools["heard"] = "No thanks."
    data = send(admin_client, call, 1).json()
    assert data["ended"] and "Lunch today: unknown" in data["summary"]
    asked = speech_tools["requests"]
    assert {r["language"] for r in asked if r["do"] == "hear"} == {"en"}
    assert all(r["mac_voice"] and " und " not in r["text"] for r in asked if r["do"] == "say")
    text = admin_client.get(url(call, "talk")).content.decode()
    assert "Refused, no further contact" in text and "Lunch today: unknown" in text


def test_german_stays_the_default_and_speaks_with_piper(admin_client, campaign, speech_tools):  # noqa: F811
    start(admin_client, campaign)
    call = VoiceCall.objects.get()
    admin_client.post(url(call, "disclosure"))
    assert voice.language_of(call) == "de"
    assert all("mac_voice" not in request for request in speech_tools["requests"])
    del call.settings["language"]  # As saved before there was a choice.
    assert voice.read_script(call).copy["locale"] == "de-DE"


def test_an_unknown_language_starts_no_call(admin_client, campaign):
    start(admin_client, campaign, language="fr")
    assert VoiceCall.objects.count() == 0


@pytest.mark.parametrize(("absent", "affected"), [("speak_model", "de"), ("mac_say", "en")])
def test_one_missing_voice_leaves_the_other_language_usable(
    admin_client, campaign, settings, tmp_path, monkeypatch, absent, affected
):
    tools = dict.fromkeys(("python", "listen_model", "speak_model", "mac_say"), tmp_path)
    settings.VOICE = {**settings.VOICE, **tools, absent: tmp_path / "absent"}
    monkeypatch.setattr("outreach.voice_views.has_model", lambda ai: True)
    for language in LANGUAGES:
        call = voice.create_call(campaign, "Musterwerk", language)
        missing = admin_client.get(url(call, "status")).json()["missing"]
        word = pick(language, "speech tool", "Sprachwerkzeug")
        assert missing == ([f"{word} absent"] if language == affected else [])
