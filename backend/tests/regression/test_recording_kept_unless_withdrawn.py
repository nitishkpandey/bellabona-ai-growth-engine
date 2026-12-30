"""Findings of the review of 30 December 2026: ordinary sentences deleted the recording.

Deleting cannot be undone. So a word such as "end" or "back" only counts when it is about the
recording. What stays unclear is asked, and during a call the language model alone never deletes
anything.
"""

import pytest

from engines.outreach_engine import english, german, voice
from tests.integration.test_voice_calls import private_folder, talk  # noqa: F401

RULES = {"de": german, "en": english}

KEPT = [
    ("en", "You can record this, but I have to end at three."),
    ("en", "You can record this but I have to stop at noon."),
    ("en", "The recording is fine. We cancel our caterer next month."),
    ("en", "You can record us, we want to quit our canteen contract."),
    ("en", "We don't want to store our data in the cloud."),
    ("en", "We do not want to keep our data on foreign servers."),
    ("en", "You can record this and I have to end at three."),
    ("en", "The recording is fine and we cancel our caterer next month."),
    ("en", "The recording is okay because we stop at noon."),
    ("en", "The recording is fine. We want to cancel this contract with our caterer."),
    ("en", "The recording is fine. We have a canteen, but we want to stop that."),
    ("en", "You can record this until we end the call."),
    ("de", "Ich bin nicht gegen die Aufnahme."),
    ("en", "I'm not against the recording."),
    ("de", "Sie dürfen aufnehmen, bis wir das Gespräch beenden."),
    ("de", "Die Aufnahme ist in Ordnung. Unser Catering läuft aus, das beenden wir."),
    ("de", "Die Aufnahme ist okay und ich rufe Sie morgen zurück."),
    ("de", "Die Aufnahme ist in Ordnung, denn wir beenden bald den Vertrag."),
    ("de", "Die Aufnahme ist okay. Ich rufe Sie morgen zurück."),
    ("de", "Sie dürfen aufnehmen, aber ich muss um drei beenden."),
    ("de", "Sie können aufzeichnen, ich komme gleich zurück."),
    ("de", "Die Aufnahme ist in Ordnung, den Vertrag mit dem Caterer beenden wir."),
    ("de", "Wir möchten unsere Daten nicht in der Cloud speichern."),
    ("de", "Unsere Daten sollen nicht auf fremden Servern gespeichert werden."),
]
WITHDRAWN = [
    ("en", "Please stop recording."),
    ("en", "You can record this, no, please stop it."),
    ("en", "The recording, please delete it."),
    ("en", "Actually, the recording: cancel that."),
    ("en", "I have to end at three, and please stop the recording."),
    ("en", "I don't want you to store this call in the cloud."),
    ("en", "Do not keep my data."),
    ("en", "Please don't store our data on your servers."),
    ("en", "Delete our data that you keep in your system."),
    ("en", "About the recording: I object."),
    ("en", "The recording is on and I want you to stop it."),
    ("en", "We keep our data in the cloud, so please stop recording on this system."),
    ("de", "Ich möchte nicht, dass Sie unsere Daten auf Ihren Servern speichern."),
    ("de", "Löschen Sie unsere Daten, die Sie in Ihrem System gespeichert haben."),
    ("de", "Zur Aufnahme: Ich widerspreche."),
    ("de", "Die Aufnahme, bitte sofort löschen."),
    ("de", "Die Aufnahme läuft und ich möchte, dass Sie das beenden."),
    ("de", "Zur Aufnahme: Bitte beenden Sie das."),
    ("de", "Die Aufzeichnung, löschen Sie alles."),
    ("de", "Ich nehme meine Einwilligung zurück."),
    ("de", "Ich muss los, und beenden Sie bitte die Aufnahme."),
    ("de", "Ich möchte nicht, dass Sie die Aufnahme in der Cloud speichern."),
    ("de", "Bitte speichern Sie meine Daten nicht."),
]
PERMITTED = [
    ("en", "Yes, you may."),
    ("en", "Yes, you can."),
    ("en", "Yes, you may do that."),
    ("en", "Sure, you can."),
    ("de", "Ja, dürfen Sie."),
    ("de", "Ja, das dürfen Sie."),
    ("de", "Ja, das können Sie gerne machen."),
]
# Said while the recording runs. Going on without a word would ignore the objection.
APPROVED_THEN_REFUSED = [
    ("en", "The recording is okay. Actually, I'd like you to stop."),
    ("en", "You can record this. On second thought, I object."),
    ("en", "The recording is fine. No, I'd rather not."),
    ("en", "The recording is okay. Wait, I don't want you to do that."),
    ("de", "Die Aufnahme ist okay. Nein, ich widerspreche."),
    ("de", "Die Aufnahme ist okay. Moment, ich möchte, dass Sie aufhören."),
    ("de", "Die Aufnahme ist in Ordnung. Ach nein, lieber nicht."),
    ("de", "Die Aufnahme ist okay. Ich möchte das doch nicht."),
]


@pytest.mark.parametrize("language, text", KEPT)
def test_an_ordinary_sentence_never_deletes_the_recording(language, text):
    assert not RULES[language].withdraws_recording(text)
    assert not RULES[language].refuses_recording(text)


@pytest.mark.parametrize("language, text", WITHDRAWN)
def test_a_withdrawal_still_deletes_it(language, text):
    assert RULES[language].withdraws_recording(text)


@pytest.mark.parametrize("language, text", APPROVED_THEN_REFUSED)
def test_an_objection_after_an_approval_is_never_ignored(language, text):
    rules = RULES[language]
    assert rules.withdraws_recording(text) or rules.doubts_recording(text)
    assert not rules.agrees_to_recording(text)


@pytest.mark.parametrize("language, text", PERMITTED)
def test_a_short_permission_is_a_yes(language, text):
    assert RULES[language].agrees_to_recording(text)


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "You can go."),
        ("en", "Yes, you can call me."),
        ("en", "Can you?"),
        ("en", "Yes, you may stop."),
        ("en", "You may not."),
        # The question ends with "I will end the call and delete the recording."
        ("en", "You can do that."),
        ("en", "You may do that."),
        ("en", "You can go on."),
        ("en", "You can continue."),
        ("de", "Das können Sie gerne machen."),
        ("de", "Ja, können Sie bitte"),  # Cut off: "... aufhören".
        ("de", "Ja, können Sie"),
        ("de", "Dürfen Sie das?"),
        ("de", "Dürfen Sie das"),
        ("de", "Ja, Sie dürfen mich anrufen."),
        ("de", "Das dürfen Sie nicht."),
    ],
)
def test_a_permission_for_something_else_is_none(language, text):
    assert not RULES[language].agrees_to_recording(text)


@pytest.mark.django_db
def test_the_call_goes_on_after_a_promise_to_call_back(talk):  # noqa: F811
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    talk.say("Die Aufnahme ist okay. Ich rufe Sie morgen zurück.", "answer")
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", False)
    assert folder.exists()


@pytest.mark.django_db
def test_a_guess_of_the_model_asks_and_does_not_delete(talk):  # noqa: F811
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    asked = talk.say("Ich rufe Sie morgen zurück.", "withdraw_consent")
    assert "Darf ich weiter aufzeichnen?" in asked
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", True)
    assert folder.exists()
    talk.say("Ja, das dürfen Sie.", None)
    assert (talk.call.state["paused"], folder.exists()) == (False, True)
