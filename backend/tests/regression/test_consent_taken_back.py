"""Findings of the second review of 30 December 2026: consent taken back, and ordinary remarks.

A withdrawal without the word "recording" was missed, so the recording went on. Remarks about a
number, a fridge or somebody else's approval deleted it. What names something else is left alone,
a clear withdrawal deletes, and whatever lies between pauses the recording and is asked about.
"""

import pytest

from engines.outreach_engine import english, german, voice
from tests.integration.test_voice_calls import Typed, private_folder, talk  # noqa: F401

RULES = {"de": german, "en": english}

TAKEN_BACK = [
    ("en", "I revoke my agreement."),
    ("en", "I revoke my agreement immediately."),
    ("en", "I withdraw my agreement to this call."),
    ("en", "We don't store calls here and I don't want this conversation saved."),
    ("en", "I don't want you to store anything on your computer."),
    ("en", "You may not keep anything on your side."),
    ("de", "Löschen Sie das mit dem Gespräch."),
    ("en", "I withdraw my permission."),
    ("en", "I take back my approval."),
    ("en", "I've changed my mind, I no longer agree to this."),
    ("en", "I don't agree to that any more."),
    ("en", "We no longer agree."),
    ("en", "Don't keep anything on file."),
    ("en", "I don't want you to keep anything on file."),
    ("en", "I'd rather we don't keep this call."),
    ("en", "We keep talking but please don't save this call."),
    ("en", "I withdraw my consent from earlier."),
    ("de", "Ich ziehe meine Einwilligung von vorher zurück."),
    ("de", "Ich nehme die Zustimmung vom Anfang zurück."),
    ("de", "Löschen Sie das mit sofortiger Wirkung."),
    ("de", "Ich widerrufe mein Einverständnis."),
    ("de", "Ich ziehe meine Zustimmung zurück."),
    ("de", "Ich stimme dem nicht mehr zu."),
    ("de", "Wir stimmen nicht länger zu."),
    ("de", "Ich gebe keine Einwilligung."),
    ("en", "Wipe the recording."),
    ("en", "Please don't record this and wipe everything."),
    ("en", "We don't want that stored."),
    ("en", "I don't want you to store that in our office system."),
    ("en", "We don't want to store this call in the office."),
]
ASKED = [
    ("en", "I've changed my mind."),
    ("en", "Actually, I changed my mind."),
    ("en", "I changed my mind, please stop."),
    ("en", "Hang on, I've changed my mind."),
    ("en", "You can't use this any more, I changed my mind."),
    ("en", "Delete that file."),
    ("en", "I didn't agree to this."),
    ("en", "I never agreed to that."),
    ("en", "I'm no longer okay with this."),
    ("en", "I'm not comfortable with that."),
    ("en", "I've changed my mind about this."),
    ("en", "I've changed my mind, I want to stop."),
    ("en", "I'm not withdrawing my consent."),
    ("en", "No, I don't want to withdraw my consent."),
    ("en", "If I revoke my agreement, what happens?"),
    ("en", "I'd like to take my agreement back."),
    ("en", "I don't give approval, my boss does."),
    ("en", "Without works council consent we can't change anything."),
    ("en", "Please delete that last number and make it ninety."),
    ("de", "Ohne die Zustimmung der Kollegen geht das nicht."),
    ("de", "Ohne die Zustimmung des Vermieters geht das nicht."),
    ("de", "Ich hab es mir anders überlegt."),
    ("de", "Ich habe meine Meinung geändert."),
    ("de", "Ich stimme nicht zu."),
    ("de", "Ich habe es mir anders überlegt, ich bin dagegen."),
    ("de", "Ich habe es mir anders überlegt."),
    ("de", "Moment, ich habe mir das anders überlegt."),
    ("de", "Ich habe dem nie zugestimmt."),
    ("de", "Dem stimme ich nicht zu."),
    ("de", "Das ist mir jetzt doch nicht recht."),
    ("en", "I want this wiped."),
    ("en", "I'd like that wiped, please."),
    ("en", "Wipe it."),
    ("en", "I'm not interested, wipe everything you have on me."),
    ("en", "I'm not interested, I want this deleted from your system."),
    ("en", "Wipe all my data."),
    ("de", "Kein Interesse, ich möchte, dass meine Daten gelöscht werden."),
    ("de", "Ich möchte, dass dieses Gespräch gelöscht wird."),
    ("de", "Kein Interesse an Ihrem Angebot, ich möchte, dass das gelöscht wird."),
    ("en", "Can you wipe the recording?"),
    ("en", "We would like all of this deleted."),
    ("de", "Ich möchte, dass das gelöscht wird."),
]
ABOUT_SOMETHING_ELSE = [
    ("en", "We don't want to store that in our kitchen."),
    ("en", "We don't want to keep it in the fridge."),
    ("en", "We wipe the tables ourselves."),
    ("en", "After lunch we wipe everything down ourselves."),
    ("de", "Dem Preis stimme ich nicht zu."),
    ("en", "I want this delivered at noon."),
    ("de", "Wir wollen das nicht in unserer Küche lagern."),
    ("en", "Delete that last number, it's sixty."),
    ("en", "Please erase that last figure, it's ninety people."),
    ("en", "I had to delete it from my calendar, sorry."),
    ("en", "Delete the last item, it's sixty."),
    ("en", "I had to delete the item from my calendar, sorry."),
    ("en", "Delete the Italian one."),
    ("en", "We had a caterer, but we cancelled our agreement."),
    ("en", "The landlord revoked our permission, so we have no kitchen."),
    ("de", "Das stimmt nicht mehr zu hundert Prozent."),
    ("de", "Die Stimmung in der Kantine ist nicht mehr zu retten."),
    ("de", "Unser Betriebsrat stimmt dem nicht mehr zu."),
    ("en", "We don't keep anything in the fridge."),
    ("en", "We can't store anything in our kitchen."),
    ("en", "We do not store it, we have no fridge."),
    ("en", "Don't keep anything warm, we eat at once."),
    ("en", "Without the team's consent this won't work."),
    ("en", "I don't agree with the price."),
    ("en", "We do not agree to such a price."),
    ("en", "I've changed my mind, Tuesday is better."),
    ("en", "I'm not comfortable with a long contract."),
    ("de", "Ohne das Einverständnis vom Team geht das nicht."),
    ("de", "Ohne die Zustimmung unserer Kollegen geht das nicht."),
    ("de", "Wir brauchen die Erlaubnis vom Vermieter."),
    ("de", "Löschen Sie das mit den sechzig, es sind achtzig."),
    ("de", "Wir speichern nichts, wir haben keinen Kühlschrank."),
    ("de", "Ich habe es mir anders überlegt, Dienstag passt besser."),
    ("de", "Dem Preis stimme ich nicht zu."),
]
# Asked about or deleted, but never passed over.
NOT_PASSED_OVER = [
    ("en", "There's no consent any more."),
    ("en", "That's my permission withdrawn."),
    ("en", "Delete this whole meeting."),
    ("en", "Nothing of this should be stored."),
    ("en", "There's no consent from me for this."),
    ("de", "Nichts davon will ich gespeichert haben."),
    ("de", "Speichern wir das bitte nicht."),
    ("de", "Ich möchte nicht, dass wir speichern."),
    ("de", "Die Einwilligung vom Anfang gilt nicht mehr."),
]
STAYS = [
    ("en", "Let's not end the call yet."),
    ("en", "Let us not hang up yet."),
    ("en", "I'm not hanging up, go on."),
    ("en", "I am not going to hang up, please continue."),
    ("en", "I won't hang up."),
    ("en", "We're not ending the call."),
    ("de", "Ich lege nicht auf, reden Sie weiter."),
    ("de", "Ich werde nicht auflegen."),
    ("en", "I'm not gonna hang up."),
    ("de", "Ich breche das Gespräch nicht ab."),
]


@pytest.mark.parametrize("language, text", TAKEN_BACK)
def test_consent_taken_back_in_other_words_deletes(language, text):
    assert RULES[language].withdraws_recording(text)
    assert not RULES[language].agrees_to_recording(text)


@pytest.mark.parametrize("language, text", ASKED)
def test_a_possible_withdrawal_is_asked_about_and_deletes_nothing(language, text):
    assert RULES[language].doubts_recording(text)
    assert not RULES[language].withdraws_recording(text)


@pytest.mark.parametrize("language, text", NOT_PASSED_OVER)
def test_a_withdrawal_in_unusual_words_is_never_passed_over(language, text):
    assert RULES[language].withdraws_recording(text) or RULES[language].doubts_recording(text)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "I'm not hanging up and please stop recording me."),
        ("en", "I'm not hanging up stop recording"),
        ("en", "I'm not ending the call, but is it being saved?"),
        ("en", "I'm not ending the call but it must not be saved."),
        ("de", "Legen Sie nicht auf und löschen Sie die Aufnahme."),
    ],
)
def test_whoever_stays_but_doubts_the_recording_is_asked(campaign, monkeypatch, language, text):
    """The wish to stay was cut out, and with it the reason to stop recording."""
    call = Typed(voice.create_call(campaign, "Musterwerk", language), monkeypatch)
    call.agree()
    call.say(text, "unclear")
    assert call.call.outcome == "consent_withdrawn" or call.call.state["paused"]


@pytest.mark.parametrize("language, text", ABOUT_SOMETHING_ELSE)
def test_a_remark_about_something_else_leaves_the_recording_alone(language, text):
    rules = RULES[language]
    assert not rules.withdraws_recording(text) and not rules.doubts_recording(text)
    assert not rules.refuses_recording(text)


@pytest.mark.parametrize("language, text", STAYS)
def test_whoever_stays_on_the_line_does_not_end_the_call(language, text):
    assert not RULES[language].is_refusal(text)
    assert RULES[language].after_wish_to_stay(text) == ""


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Two caterers deliver here."),
        ("en", "Three restaurants are nearby."),
        ("de", "Zwei Caterer liefern hierher."),
        ("de", "Drei Lieferdienste kommen zu uns."),
        ("de", "Zwei Cateringfirmen beliefern uns."),
    ],
)
def test_suppliers_are_no_people_on_site(language, text):
    assert RULES[language].people_mentioned(text) == set()


@pytest.mark.django_db
def test_a_change_of_mind_pauses_and_a_no_then_deletes(talk):  # noqa: F811
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    asked = talk.say("Ich habe es mir anders überlegt.", None)
    assert "Darf ich weiter aufzeichnen?" in asked
    assert (talk.call.outcome, talk.call.state["paused"], folder.exists()) == ("open", True, True)
    talk.say("Nein.", None)
    assert (talk.call.outcome, folder.exists()) == ("consent_withdrawn", False)


@pytest.mark.parametrize(
    "language, text",
    [
        ("en", "Let's end the call."),
        ("de", "Rufen Sie mich nicht an."),
        ("de", "Rufen Sie mich bitte nicht mehr an."),
        ("de", "Rufen Sie mich vor Weihnachten nicht mehr an."),
        ("de", "Rufen Sie mich nicht am Handy an."),
        ("de", "Rufen Sie mich nach Möglichkeit nicht an."),
        ("de", "Rufen Sie um Gottes willen nicht an."),
        ("de", "Rufen Sie mich ab heute nicht an."),
        ("de", "Rufen Sie mich ab Montag nicht an."),
        ("de", "Rufen Sie mich vor allem nicht an."),
    ],
)
def test_a_wish_to_end_beside_a_similar_remark_still_ends(language, text):
    assert RULES[language].is_refusal(text)


@pytest.mark.parametrize(
    "text",
    [
        "Rufen Sie mich nicht vor zehn an.",
        "Rufen Sie mich vor zehn Uhr bitte nicht an.",
        "Bitte rufen Sie mich nicht am Freitag an.",
        "Rufen Sie mich nicht morgen an.",
    ],
)
def test_a_time_that_does_not_suit_is_no_refusal(text):
    assert not german.is_refusal(text)


def test_cleaning_the_tables_does_not_delete_the_recording():
    text = "The recording is fine. After lunch we wipe everything down ourselves."
    assert not english.withdraws_recording(text)


def test_no_wipe_it_is_an_answer_to_the_question():
    assert english.refuses_recording("No, wipe it.")


def test_a_dropped_line_is_no_wish_to_end():
    assert not english.is_refusal("I didn't hang up, the line dropped.")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "language, text",
    [
        ("de", "Bitte rufen Sie nicht mehr an, das ist mir nicht recht."),
        ("en", "Don't call again, I'm not happy with this."),
    ],
)
def test_a_refusal_with_displeasure_stays_a_refusal(campaign, monkeypatch, language, text):
    """Otherwise "do not contact" would be lost, and nobody spoke about the recording."""
    call = Typed(voice.create_call(campaign, "Musterwerk", language), monkeypatch)
    call.agree()
    call.say(text, "unclear")
    assert call.call.outcome == "refused"


@pytest.mark.parametrize(
    "language, text, own",
    [
        ("en", "Everybody brings their own lunch.", True),
        ("de", "Jeder muss sein Essen selbst mitbringen.", True),
        ("de", "Alle bringen ihre eigenen Brote mit.", True),
        ("en", "We have our own lunch restaurant downstairs.", False),
        ("en", "Nobody brings their own lunch, we have a staff restaurant.", False),
        ("de", "Niemand bringt sein eigenes Essen mit, wir haben ein Casino.", False),
    ],
)
def test_own_food_is_told_from_a_place_to_eat(language, text, own):
    assert RULES[language].brings_own_food(text) is own


@pytest.mark.django_db
def test_own_lunch_is_not_saved_as_a_canteen(talk):  # noqa: F811
    """The model hears a canteen in it."""
    talk.agree()
    talk.say("120 Leute.", "answer", attendance=120)
    talk.say("Bei uns bringt jeder sein eigenes Essen mit.", "has_canteen", lunch="canteen")
    assert talk.call.state["lunch"] == "own_food"
    assert talk.call.state["objections"] == {}
