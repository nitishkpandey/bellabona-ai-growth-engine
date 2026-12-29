"""Findings of the second review of 29 December 2026: what lets the recording go on.

After "May I go on recording?" there are three answers. A full, plain yes goes on. A clear no
deletes the recording. Everything else is asked again, and three times without a yes is a no.
"""

import pytest

from engines.outreach_engine import english, german, voice
from tests.integration.test_voice_calls import private_folder, talk  # noqa: F401

RULES = {"de": german, "en": english}

YES = [
    ("de", "Ja."),
    ("de", "Ja, sehr gerne."),
    ("de", "Ja natürlich, zeichnen Sie ruhig weiter auf."),
    ("de", "Klar, Sie können das Gespräch aufnehmen."),
    ("de", "Kein Problem, Sie dürfen weiter aufzeichnen."),
    ("de", "Die Aufnahme darf weiterlaufen."),
    ("de", "Ja, die Aufnahme ist in Ordnung."),
    ("de", "Auf jeden Fall."),
    ("en", "Yes please."),
    ("en", "Of course, keep recording."),
    ("en", "Yes, go ahead."),
    ("en", "The recording is fine with me."),
    ("en", "No problem, you can carry on recording."),
    ("en", "I don't mind the recording."),
]
UNCLEAR = [
    ("de", "Ja, der Termin passt mir."),
    ("de", "Ja, um zehn Uhr passt es mir."),
    ("de", "Ja, bis zehn Uhr dürfen Sie aufnehmen."),
    ("de", "Ja, danke, bis dann."),
    ("de", "Ja, bis Freitag."),
    ("de", "Ja, eigentlich schon."),
    ("de", "Ja, vielleicht."),
    ("de", "Ja, ich stimme zu, aber"),
    ("de", "Ich stimme zu, wenn es sein muss."),
    ("de", "Kein Problem."),
    ("de", "Okay."),
    ("de", "Gerne."),
    ("de", "Meinetwegen."),
    ("de", "Klar, warum nicht."),
    ("de", "Das weiß ich nicht."),
    ("de", "Wofür brauchen Sie das?"),
    ("de", "Ja?"),
    ("de", "Ja, ich habe ein Gespräch."),
    ("de", "Ich habe nichts gegen die Aufnahme an sich."),
    # Speech recognition loses question marks.
    ("de", "Zeichnen Sie das auf"),
    ("de", "Nehmen Sie das auf"),
    ("de", "Dürfen Sie das aufnehmen"),
    ("de", "Können Sie das Gespräch aufzeichnen"),
    ("de", "ja dürfen sie das aufnehmen"),
    ("de", "Ja, zeichnen Sie weiter auf"),
    ("de", "Keine Ahnung."),
    ("de", "Das habe ich nicht verstanden."),
    ("de", "Ich verstehe Sie gerade nicht."),
    ("en", "Are you recording this"),
    ("en", "I don't understand."),
    ("en", "I can't hear you."),
    ("en", "Yes, until the end."),
    # A polite or approving "not" is no wish to delete anything.
    ("de", "Ja, das macht mir nichts aus."),
    ("de", "Da habe ich nichts gegen."),
    ("de", "Ja, wieso nicht."),
    ("de", "Ja, warum denn nicht."),
    ("de", "Ja, lassen Sie uns weitermachen."),
    ("de", "Nein, kein Problem."),
    ("de", "Nein, das stört mich nicht."),
    ("de", "Nö, passt schon."),
    ("de", "Ja, machen Sie von mir aus weiter."),
    ("de", "Ja, ich bin nicht dagegen."),
    ("de", "Ja, hören Sie nicht auf."),
    ("de", "Ja, Sie brauchen die Aufnahme nicht zu beenden."),
    ("de", "Nein, das würde mir nichts ausmachen."),
    ("de", "Ich bin einverstanden, dass Sie aufhören."),
    ("en", "Yes, you don't have to stop recording."),
    ("en", "You don't need to stop."),
    ("en", "No, I won't object."),
    ("en", "Yes, leave it recording."),
    ("en", "Yes, I will stop you if I need to."),
    ("en", "Yes, the recording doesn't bother me."),
    ("de", "Ja, die Aufnahme ist kein Thema."),
    ("de", "Ja, gegen die Aufnahme spricht nichts."),
    ("en", "Yes, leave it running."),
    ("en", "I don't see why not."),
    ("en", "No, that's fine."),
    ("en", "No, I don't mind."),
    ("en", "Yes, it doesn't bother me."),
    ("en", "Yes, don't stop recording."),
    ("en", "Yeah, right."),
    ("en", "I agree on the date."),
    ("en", "I agree, you can go."),
    ("en", "I agree with you."),
    ("en", "I agree with my boss."),
    ("en", "Sure, call me at ten."),
    ("en", "Yes, let us go."),
    ("en", "Yes, you can go."),
    ("en", "Yes, just the date and time."),
    ("en", "Yes, ten o'clock works for me."),
    ("en", "Yes, for now."),
    ("en", "Yes, if you must."),
    ("en", "No problem."),
    ("en", "I don't mind."),
    ("en", "Okay."),
    ("en", "Maybe."),
    ("en", "I'm not sure."),
    ("en", "Yes, why not."),
    ("en", "What do you need it for?"),
]
NO = [
    ("de", "Nein."),
    ("de", "Lieber nicht."),
    ("de", "Ja, hört auf."),
    ("de", "Einverstanden, hört auf."),
    ("de", "Kein Problem, hören Sie auf."),
    ("de", "Ja, lassen Sie das."),
    ("de", "Ja, machen Sie das aus."),
    ("de", "Nein, bitte nicht."),
    ("de", "Das möchte ich nicht."),
    ("de", "Nein danke, hören Sie bitte mit der Aufnahme auf."),
    ("de", "Auf keinen Fall."),
    ("en", "No."),
    ("en", "No, don't do that."),
    ("en", "I don't want that."),
    ("en", "Please don't."),
    ("en", "Absolutely not."),
    ("en", "I'd rather not."),
    ("en", "I agree to stop."),
    ("en", "Yes, stop that."),
    ("en", "Yes, turn it off."),
    ("en", "No problem, please stop."),
]


@pytest.mark.parametrize("language, text", YES)
def test_a_full_yes_lets_the_recording_go_on(language, text):
    assert RULES[language].agrees_to_recording(text)
    assert not RULES[language].refuses_recording(text)


@pytest.mark.parametrize("language, text", UNCLEAR)
def test_anything_unclear_is_neither_yes_nor_no(language, text):
    assert not RULES[language].agrees_to_recording(text)
    assert not RULES[language].refuses_recording(text)


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Okay, turn the recording off."),
        ("en", "Sure, please switch the recording off."),
        ("de", "Okay, lassen Sie die Aufnahme."),
        ("de", "Ja, die Aufnahme ist okay, wenn mein Chef zustimmt."),
        ("de", "Gut, die Aufnahme ist in Ordnung, solange sie keiner hört."),
        ("de", "Okay, hören Sie bitte mit der Aufnahme auf."),
        ("de", "Gut, lassen Sie das mit der Aufnahme."),
        ("de", "Okay, Aufnahme bitte aus."),
        ("de", "Die Aufnahme ist in Ordnung, vorausgesetzt, sie bleibt intern."),
        ("de", "Ja gut, die Aufnahme ist mir nicht so recht."),
        ("de", "Haben Sie die ganze Zeit aufgenommen?"),
        ("de", "Ich will nicht die ganze Zeit aufgenommen werden."),
        ("de", "Werden wir gerade aufgenommen?"),
        ("de", "Nehmen Sie das auf oder nicht?"),
        ("de", "Löschen Sie, was ich gerade gesagt habe."),
        ("de", "Schalten Sie das Band aus."),
        ("de", "Bitte nehmen Sie unsere Preise nicht auf."),
        ("en", "I don't want this to be stored."),
        ("en", "Please don't save this."),
        ("en", "Please turn off the recorder."),
        ("en", "Do you record all your calls?"),
        ("en", "Is this conversation being stored?"),
        ("en", "Delete what I just said."),
        ("en", "Okay, leave the recording off."),
        ("en", "The recording is fine as long as it stays internal."),
        ("en", "The recording is okay, provided nobody else hears it."),
        ("en", "Fine, record this for my colleagues only."),
    ],
)
def test_a_wish_or_condition_about_a_running_recording_is_never_missed(language, text):
    rules = RULES[language]
    assert rules.withdraws_recording(text) or rules.doubts_recording(text)


@pytest.mark.parametrize(
    "text", ["Ja, lassen Sie die Aufnahme ruhig laufen.", "Die Aufnahme ist okay."]
)
def test_a_wish_to_let_it_run_is_no_doubt(text):
    assert not german.withdraws_recording(text) and not german.doubts_recording(text)


@pytest.mark.parametrize(
    "language, text",
    [
        ("de", "Ohne meine Zustimmung geht hier nichts."),
        ("de", "Ohne Zustimmung des Einkaufs geht nichts."),
        ("de", "Ja, Sie brauchen die Aufnahme nicht zu beenden."),
        ("de", "Ja, dafür brauche ich keine Zustimmung."),
        ("de", "Darüber haben wir keine Aufzeichnungen."),
        ("de", "Die Aufnahme neuer Lieferanten ist gestoppt."),
        ("de", "Mit den Preisen waren wir nicht mehr einverstanden."),
        ("de", "Ja, die Aufnahme ist kein Thema."),
        ("de", "Ja, gegen die Aufnahme spricht nichts."),
        ("de", "Entschuldigung, mein Mikrofon war ausgeschaltet."),
        ("en", "No, I don't need anyone's consent."),
        ("en", "Attendance isn't recorded anywhere."),
        ("en", "Yes, the recording doesn't bother me."),
        ("en", "Sorry, I had to mute my microphone."),
        ("en", "Nothing happens without my approval."),
        ("en", "Yes, you don't have to stop recording."),
    ],
)
def test_neither_a_purchase_nor_a_negated_stop_deletes_the_recording(language, text):
    assert not RULES[language].withdraws_recording(text)


@pytest.mark.parametrize("language, text", NO)
def test_a_no_is_a_no_also_behind_a_polite_yes(language, text):
    assert not RULES[language].agrees_to_recording(text)
    assert RULES[language].refuses_recording(text)


def paused(talk):  # noqa: F811
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    talk.say("Was passiert mit der Aufnahme?", None)
    assert talk.call.state["paused"]
    return folder


@pytest.mark.django_db
def test_an_unclear_answer_keeps_the_recording_paused_and_asks_again(talk):  # noqa: F811
    folder = paused(talk)
    for text in ("Ja, der Termin passt mir.", "Kein Problem."):
        assert "Darf ich weiter aufzeichnen?" in talk.say(text, "confirm")
        assert (talk.call.outcome, talk.call.state["paused"]) == ("open", True)
        assert folder.exists()
    talk.say("Ja, Sie dürfen weiter aufzeichnen.", None)
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", False)
    assert folder.exists()


@pytest.mark.django_db
def test_three_answers_without_a_yes_delete_the_recording(talk):  # noqa: F811
    folder = paused(talk)
    for text in ("Okay.", "Meinetwegen.", "Vielleicht."):
        assert folder.exists()
        talk.say(text, None)
    assert (talk.call.outcome, folder.exists()) == ("consent_withdrawn", False)


@pytest.mark.django_db
def test_earlier_misunderstandings_do_not_use_up_the_question(talk):  # noqa: F811
    talk.agree()
    talk.say("Hm.", "unclear")
    talk.say("Tja.", "unclear")
    talk.say("Was passiert mit der Aufnahme?", None)
    talk.say("Okay.", None)
    assert (talk.call.outcome, talk.call.state["paused"]) == ("open", True)


@pytest.mark.django_db
def test_a_wish_to_stop_is_not_overruled_while_it_records(talk):  # noqa: F811
    talk.agree()
    talk.say("Ja, hört auf.", "withdraw_consent")
    assert talk.call.outcome == "consent_withdrawn"


@pytest.mark.django_db
def test_an_unhappy_remark_stops_recording_until_it_is_cleared_up(talk):  # noqa: F811
    talk.agree()
    asked = talk.say("Gegen die Aufnahme kann ich nichts machen.", "answer")
    assert talk.call.state["paused"] and "Darf ich weiter aufzeichnen?" in asked
