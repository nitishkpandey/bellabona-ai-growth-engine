"""Findings in real calls of 30 December 2026: "What does Bella&Bona do?" ended the call.

The name was misheard, the model took the question for a wrong contact, and no reply said what
the company offers. Such a question gets an answer, and the call goes on.
"""

import pytest

from engines.outreach_engine import english, german, voice
from integrations.voice import speech
from tests.integration.test_voice_calls import Typed, private_folder, talk  # noqa: F401

RULES = {"de": german, "en": english}
ASKED = [
    ("en", "What does Bell and Bauna does?"),
    ("en", "What does Bella&Bona do?"),
    ("en", "What service do you provide?"),
    ("en", "Which services do you offer?"),
    ("en", "Sorry, what do you do exactly?"),
    ("en", "And what is it that you do?"),
    ("en", "What does your company do"),
    ("en", "What is Bella and Bona?"),
    ("en", "Yeah, and can you please tell me some details?"),
    ("en", "Could you tell me a bit more?"),
    ("de", "Was macht Bella&Bona?"),
    ("de", "Was macht Bella und Bona eigentlich?"),
    ("de", "Was machen Sie genau?"),
    ("de", "Was bieten Sie denn an?"),
    ("de", "Welche Leistungen bieten Sie an?"),
    ("de", "Was ist Bella und Bona?"),
    ("de", "Können Sie mir etwas mehr erzählen?"),
    ("de", "Erzählen Sie mir bitte mehr Details."),
]
OTHER = [
    ("en", "What do you do with leftovers?"),
    ("en", "What does a meal cost?"),
    ("en", "What do we do on Fridays?"),
    ("en", "Can you tell me more about allergens?"),
    ("en", "What do you offer for vegans?"),
    ("en", "We do what we can."),
    ("en", "I told them what you do."),
    ("de", "Was machen wir freitags?"),
    ("de", "Was machen Sie mit den Resten?"),
    ("de", "Was kostet ein Gericht?"),
    ("de", "Was bieten Sie für Veganer an?"),
    ("de", "Können Sie mir mehr zu Allergenen sagen?"),
]


@pytest.mark.parametrize("language, text", ASKED)
def test_a_question_about_the_offer_is_recognised(language, text):
    assert RULES[language].beside_offer_question(text) == ""


@pytest.mark.parametrize("language, text", OTHER)
def test_other_questions_are_not_about_the_offer(language, text):
    assert RULES[language].beside_offer_question(text) is None


@pytest.mark.parametrize("misread", ["wrong_contact", "asks_identity", "asks_other", "unclear"])
def test_the_offer_is_explained_and_the_call_goes_on(talk, misread):  # noqa: F811
    talk.agree()
    reply = talk.say("Was macht Bella&Bona?", misread)
    assert "frisch gekochtes Mittagessen" in reply or "frisch zubereitetes Mittagessen" in reply
    assert "Wie viele Personen" in reply
    assert (talk.call.outcome, talk.call.state["open_questions"]) == ("open", 0)


def test_the_english_call_explains_the_offer_too(campaign, monkeypatch):
    prospect = Typed(voice.create_call(campaign, "Example", "en"), monkeypatch)
    prospect.agree()
    reply = prospect.say("What does Bell and Bauna does?", "wrong_contact")
    assert "freshly cooked lunch" in reply and "How many people" in reply
    assert prospect.call.outcome == "open"


def test_a_question_at_the_appointment_books_nothing(talk):  # noqa: F811
    before = talk.reach_proposal()
    slot = talk.slot
    reply = talk.say("Ja, und was bieten Sie an?", "confirm")
    assert "Mittagessen" in reply and "genau dieser Termin" in reply and before
    assert (talk.slot, talk.call.outcome) == (slot, "open")


def test_a_wrong_contact_who_also_asks_is_still_one(talk):  # noqa: F811
    talk.agree()
    talk.say("Ich bin nicht zuständig. Was machen Sie genau?", "wrong_contact")
    assert talk.call.outcome == "wrong_contact"


@pytest.mark.parametrize(
    "language, text, refused",
    [
        ("en", "We're not interested in snacks or catering.", True),
        ("en", "We are not interested in snacks or any delivery.", True),
        ("en", "We're not interested in meat, only vegetarian.", False),
        ("en", "We're not interested in snacks or drinks.", False),
        ("de", "Wir haben kein Interesse an Snacks oder Catering.", True),
        ("de", "Wir haben kein Interesse an Snacks oder Getränken.", False),
    ],
)
def test_turning_down_the_whole_offer_is_a_refusal(language, text, refused):
    assert RULES[language].is_refusal(text) is refused


@pytest.mark.parametrize(
    "language, text",
    [
        ("de", "Können Sie das löschen? Ich meinte sechzig."),
        ("de", "Könnten Sie das bitte löschen?"),
        ("en", "Can you delete that? I meant sixty."),
    ],
)
def test_a_question_that_does_not_name_the_recording_pauses(language, text):
    rules = RULES[language]
    assert not rules.withdraws_recording(text)
    assert rules.doubts_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Können Sie die Aufnahme löschen?",
        "Können Sie das Gespräch bitte löschen?",
        "Löschen Sie das.",
        "Können Sie das löschen? Löschen Sie die Aufnahme.",
    ],
)
def test_a_wish_that_names_it_still_deletes(text):
    assert german.withdraws_recording(text)


def test_noise_is_no_statement(monkeypatch, tmp_path):
    said = iter(["[BLANK_AUDIO]", "(water running) Yes, that works.", "What do you do?"])
    monkeypatch.setattr(speech.worker, "ask", lambda **request: {"text": next(said)})
    heard = [speech.hear(tmp_path / "x.wav", language="en") for _ in range(3)]
    assert heard == ["", "Yes, that works.", "What do you do?"]
