"""Findings of the third review of 30 December 2026: what sounds like a no, but is none.

A recording is deleted at once only if nothing in the sentence points another way. Everything mixed
or unusual pauses it and is asked about. A call ends at once only if the whole offer is refused.
"""

import pytest

from engines.outreach_engine import english, german, voice
from tests.integration.test_voice_calls import Typed, private_folder, talk  # noqa: F401

RULES = {"de": german, "en": english}

NO_DELETION = [
    ("de", "Die Aufnahme in den Verteiler wollen wir nicht."),
    ("en", "Sorry, I'm going to mute the mic, the phone is ringing."),
    ("de", "Moment, ich muss das Mikrofon ausschalten, hier ist es laut."),
    ("de", "Wir schalten unser Mikrofon kurz aus."),
    ("en", "I don't give approval for new suppliers."),
    ("de", "Dafür darf ich keine Zustimmung geben, das entscheidet der Einkauf."),
    ("en", "No the recording is fine."),
    ("en", "No, the recording is fine."),
    ("en", "I'll mute my microphone for a second."),
    ("en", "Let me switch off my microphone briefly, the phone is ringing."),
    ("en", "Please don't record me as the decision maker."),
    ("en", "Don't record that as a yes."),
    ("en", "Stop, the recording is okay, I just need a coffee."),
    ("de", "Keine Sorge die Aufnahme ist in Ordnung."),
    ("de", "Keine Angst, die Aufzeichnung stört mich nicht."),
    ("de", "Moment, ich schalte kurz mein Mikrofon aus."),
    ("de", "Für die Aufnahme neuer Kunden sind wir nicht zuständig."),
    ("de", "Die Aufnahme von Allergikern ins Menü ist nicht möglich."),
]
ASKED = [
    ("en", "I said yes earlier, but I take that back."),
    ("de", "Ich habe vorhin Ja gesagt, das nehme ich zurück."),
    ("en", "I didn't say yes to this."),
    ("de", "Ich habe nie Ja gesagt."),
    ("en", "You don't have permission for this."),
    ("en", "Please don't keep this."),
    ("en", "Turn it off, please."),
    ("de", "Schalten Sie das aus."),
    ("de", "Ich nehme mein Ja zurück."),
    ("de", "Das Ja von eben war ein Fehler, bitte weg damit."),
    ("en", "I take back what I agreed to earlier."),
    ("de", "Ich bereue, dass ich zugestimmt habe."),
    ("en", "Please get rid of the audio."),
    ("en", "I regret saying yes to that."),
    ("en", "I'd rather you got rid of what you taped."),
    ("de", "Weg mit der Aufnahme."),
    ("de", "Ich nehme zurück, was ich vorhin erlaubt habe."),
    ("de", "Ich hätte dem nicht zustimmen sollen."),
    ("en", "I shouldn't have agreed to that."),
    ("en", "Scrap the audio please."),
    ("de", "Entfernen Sie bitte die Tonaufnahme."),
]
DELETED = [
    ("de", "Löschen Sie die Aufnahme in der Cloud."),
    ("en", "Please delete the recording, if that's okay."),
    ("en", "Please delete the recording. It was good talking to you."),
    ("en", "I revoke my consent. I'm turning off my microphone now."),
    ("en", "Don't record this as I never agreed to it."),
    ("de", "Löschen Sie bitte die Aufnahme, das wäre gut."),
    ("de", "Ich mache da nicht mit. Stoppen Sie die Aufnahme."),
    ("de", "Löschen Sie bitte kurz die Aufnahme."),
    ("de", "Ich empfinde das als Überwachung, löschen Sie die Aufnahme."),
    ("de", "Löschen Sie die Aufnahme von unserem Gespräch."),
    ("de", "Löschen Sie die Aufnahme von meiner Stimme."),
    ("en", "You do not have my permission."),
    ("de", "Ich gebe keine Einwilligung."),
    ("en", "I want you to turn off the microphone."),
    ("en", "Please stop recording me now."),
    ("de", "Löschen Sie alles, was Sie aufgenommen haben."),
    ("en", "Stop recording."),
    ("en", "Please delete the recording."),
    ("en", "I don't want to be recorded."),
    ("en", "Turn off the microphone."),
    ("en", "Turn your microphone off."),
    ("en", "I withdraw my consent."),
    ("en", "No recording please."),
    ("en", "Delete everything."),
    ("de", "Bitte löschen Sie die Aufnahme."),
    ("de", "Nehmen Sie das nicht auf."),
    ("de", "Ich möchte nicht aufgenommen werden."),
    ("de", "Schalten Sie das Mikrofon aus."),
    ("de", "Keine Aufnahme bitte."),
    ("de", "Beenden Sie die Aufzeichnung."),
]
ONE_THING_ONLY = [
    ("de", "Ich muss noch ein anderes Gespräch beenden, einen Moment."),
    ("de", "Notieren Sie mich nicht als Entscheider."),
    ("en", "We're not interested in meat, only vegetarian."),
    ("en", "Don't ring the doorbell, use the side entrance."),
    ("en", "We're not interested in breakfast. Lunch would be great."),
    ("de", "Wir beenden gerade ein anderes Gespräch."),
    ("de", "Wir haben kein Interesse an Fleisch, eher vegetarisch."),
    ("de", "Ich beende noch kurz mein anderes Telefonat."),
]
REFUSED = [
    ("en", "We're not interested in cold calls."),
    ("en", "We're not interested in general."),
    ("en", "We're not interested in working with you."),
    ("en", "We're not interested in meal delivery."),
    ("en", "We're not interested in breakfast or lunch."),
    ("de", "Wir haben kein Interesse an Werbeanrufen."),
    ("de", "Wir haben keinen Bedarf an Essenslieferungen."),
    ("de", "Kein Bedarf für eine Lieferung."),
    ("de", "Kein Interesse an Frühstück oder Mittagessen."),
    ("en", "We're not interested."),
    ("en", "We're not interested in your offer."),
    ("en", "I'm not interested in this."),
    ("en", "Don't ring me again."),
    ("en", "I want to end this call."),
    ("de", "Wir haben kein Interesse."),
    ("de", "Kein Interesse an Ihrem Angebot."),
    ("de", "Wir beenden das Gespräch jetzt."),
    ("de", "Ich möchte das Gespräch beenden."),
]


@pytest.mark.parametrize("language, text", NO_DELETION)
def test_an_ordinary_remark_never_deletes_the_recording(language, text):
    rules = RULES[language]
    assert not rules.withdraws_recording(text) and not rules.refuses_recording(text)
    assert not rules.is_refusal(text)


@pytest.mark.parametrize("language, text", ASKED)
def test_a_yes_that_is_regretted_is_asked_about(language, text):
    rules = RULES[language]
    assert rules.withdraws_recording(text) or rules.doubts_recording(text)


@pytest.mark.parametrize("language, text", DELETED)
def test_a_clear_request_still_deletes_at_once(language, text):
    assert RULES[language].withdraws_recording(text)


@pytest.mark.parametrize("language, text", ONE_THING_ONLY)
def test_turning_down_one_thing_does_not_end_the_call(language, text):
    assert not RULES[language].is_refusal(text)


@pytest.mark.parametrize("language, text", REFUSED)
def test_a_clear_refusal_still_ends_the_call(language, text):
    assert RULES[language].is_refusal(text)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "language, text, yes",
    [
        ("en", "No the recording is fine.", "Yes, you may record."),
        ("de", "Keine Sorge die Aufnahme ist in Ordnung.", "Ja, Sie dürfen aufnehmen."),
    ],
)
def test_the_call_goes_on_after_such_a_remark(campaign, monkeypatch, language, text, yes):
    call = Typed(voice.create_call(campaign, "Musterwerk", language), monkeypatch)
    call.agree()
    call.say(text, "unclear")
    if call.call.state["paused"]:
        call.say(yes, "unclear")
    assert not call.call.state["paused"] and call.call.state["stage"] != "ended"


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Yes, delete the recording, that's fine."),
        ("de", "Ja, löschen Sie alles, das ist in Ordnung."),
        ("de", "Löschen Sie die Aufnahme von unserem Gespräch."),
    ],
)
def test_a_clear_no_to_the_question_is_not_asked_again(language, text):
    assert RULES[language].refuses_recording(text)
