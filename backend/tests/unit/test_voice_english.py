"""English statements read by fixed rules, with the same meaning as the German ones."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from engines.outreach_engine import english
from engines.outreach_engine.named_time import NamedTime

BERLIN = ZoneInfo("Europe/Berlin")
TODAY = dt.date(2027, 3, 3)  # A Wednesday.
CURRENT = dt.datetime(2027, 3, 8, 10, tzinfo=BERLIN)  # The proposal: Monday at ten.


def at(day, hour, minute=0, month=3):
    return dt.datetime(2027, month, day, hour, minute, tzinfo=BERLIN)


@pytest.mark.parametrize(
    "text",
    [
        "No thanks.",
        "No, thank you. Goodbye.",
        "We're not interested.",
        "Sorry, we are really not interested in this.",
        "We have no interest.",
        "We aren't interested.",
        "I wouldn't be interested.",
        "We're not that interested, no thank you.",
        "Don't call this number again.",
        "Please don't call us again about this.",
        "I do not wish to be contacted.",
        "I don't think we're interested, thanks.",
        "Please don't call me again.",
        "Do not contact us any more.",
        "Stop calling us.",
        "Take me off your list.",
        "Please end the call.",
        "I'm going to hang up now.",
        "I don't want to continue this conversation.",
        "Leave us alone.",
        "We don’t want you to call us.",
        "Stop.",
    ],
)
def test_a_plain_refusal_is_recognised(text):
    assert english.is_refusal(text)


@pytest.mark.parametrize(
    "text",
    [
        "Please don't hang up.",
        "Don't end the call yet.",
        "We already have a canteen.",
        "That is too expensive for us.",
        "It's not that we are not interested.",
        "We're not interested in a canteen, but lunch delivery would be good.",
        "No, we have nothing organised.",
        "No, I am not the right person.",
        "There is no need to apologise.",
        "Could you call me again on Thursday?",
        "Don't hesitate to call me.",
        "Don't forget to call us back.",
        "Please don't call before ten.",
        "We don't call it a canteen.",
        "Ninety people.",
    ],
)
def test_an_objection_or_a_no_is_not_a_refusal(text):
    assert not english.is_refusal(text)


@pytest.mark.parametrize(
    "text",
    [
        "Please don't hang up.",
        "Don't hang up",
        "Do not hang up, please!",
        "Please don’t end the call.",
        "Wait, please stay on the line.",
    ],
)
def test_a_wish_to_go_on_leaves_nothing_else_to_answer(text):
    assert english.after_wish_to_stay(text) == ""


def test_what_follows_a_wish_to_go_on_still_counts():
    rest = english.after_wish_to_stay("Please don't hang up, we have ninety people.")
    assert rest and "ninety" in rest
    assert english.after_wish_to_stay("We have ninety people.") is None
    assert english.after_wish_to_stay("Please hang up.") is None


@pytest.mark.parametrize(
    "text",
    [
        "Turn the microphone off.",
        "Turn the microphone off and never turn it on again.",
        "I want the microphone turned off.",
        "I would like the mic muted.",
        "Do not record, please.",
        "Please turn off the microphone.",
        "Switch the mic off, please.",
        "Can you mute the microphone?",
        "Microphone off!",
        "Stop recording.",
        "Please stop recording me.",
        "I don't want to be recorded.",
        "I do not agree to the recording.",
        "Delete the recording.",
        "Delete everything I said.",
        "I withdraw my consent.",
        "I take back my permission.",
        "You may not record this.",
        "Don't record this call.",
        "I no longer consent.",
        "You do not have my permission.",
        "Please don't save this conversation.",
        "Don't store any of this.",
    ],
)
def test_a_wish_to_end_the_recording_is_a_withdrawal(text):
    assert english.withdraws_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "I don't mind the recording.",
        "No problem, you can record this.",
        "I have no objection to the recording.",
        "Don't turn the microphone off.",
        "I need permission from my manager, not from you.",
        "We can't do that without the consent of the works council.",
        "Our staff don't like the canteen.",
        "We don't record attendance.",
        "We don't record that.",
        "No, I need my manager's approval.",
        "I can't decide that without approval.",
        "We have a good track record, no doubt.",
        "Turn off the lights at five.",
        "Please don't hang up.",
    ],
)
def test_other_statements_do_not_end_the_recording(text):
    assert not english.withdraws_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Are you recording this?",
        "What happens with the recording?",
        "Okay, but the recording makes me uncomfortable.",
        "Is this call being recorded?",
        "I don't mind the call, but the recording makes me uncomfortable.",
    ],
)
def test_a_question_about_the_recording_pauses_it(text):
    assert english.doubts_recording(text)
    assert not english.withdraws_recording(text)


@pytest.mark.parametrize(
    "text", ["Yes, you may go on recording.", "Yes, please continue.", "Yes, that's fine.", "Sure."]
)
def test_a_plain_permission(text):
    assert english.agrees_to_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Okay.",
        "Maybe.",
        "I suppose so.",
        "Yes, if you must.",
        "Yes, but delete it later.",
        "No.",
        "Hm.",
        "Yes, stop that.",
        "Sure, hold on.",
        "Yes, hang on a moment.",
        "Do I have to?",
        "",
    ],
)
def test_anything_unclear_is_no_permission(text):
    assert not english.agrees_to_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Yes.",
        "Yes, that works for me.",
        "Yes, that works for us, thank you.",
        "Yes please, that's perfect.",
        "Yeah, that date suits me.",
        "Yes, that would be great.",
        "Yes, I confirm the appointment.",
        "Yes, Monday at ten o'clock is fine.",
        "Yes, Monday the 8th of March at 10 a.m. works.",
        "Yes, half past ten works.",
        "Yes, no problem.",
        "Yes, it does.",
        "Absolutely, that suits us.",
        "Yes, that one works.",
    ],
)
def test_a_clear_yes_confirms(text):
    assert english.confirms(text)


@pytest.mark.parametrize(
    "text",
    [
        "Yes, that is my job.",
        "Yes, but only in the afternoon.",
        "Yes, maybe.",
        "Yes, if my boss agrees.",
        "Yes, I think so.",
        "Yes, we have a canteen.",
        "Yes?",
        "Is that a yes?",
        "Okay.",
        "Sounds interesting.",
        "Yes, I'll have to check.",
        "Not yes.",
        "Yes, I can hear you.",
        "Yes, could we do Tuesday?",
        "No, that doesn't work.",
        "",
    ],
)
def test_anything_else_does_not_confirm(text):
    assert not english.confirms(text)


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("We have ninety employees.", {90}),
        ("About 90 people.", {90}),
        ("Roughly ninety-five on most days.", {95}),
        ("A hundred and twenty.", {120}),
        ("One hundred twenty people.", {120}),
        ("Around 1,200 people.", {1200}),
        ("Two hundred.", {200}),
        ("Two thousand five hundred.", {2500}),
        ("Between fifty and sixty.", {50, 60}),
        ("Fifty to sixty people.", {50, 60}),
        ("Eighty percent of 200 people.", {200}),
        ("80% of them, so 160 people.", {160}),
        ("Three days a week we are 40.", {40}),
        ("On three out of five days there are 40 people.", {40}),
        ("Since 2019 we have been 45.", {45}),
        ("We are open until 6 p.m. and 70 people work here.", {70}),
        ("We have one canteen.", set()),
        ("Ninety-one people, I am the one who counts.", {91}),
        ("One hundred and one.", {101}),
        ("Ten euros per meal.", set()),
        ("I meant ninety-five, not eighty-five.", {95, 85}),
        ("Lots of people.", set()),
    ],
)
def test_numbers_of_people(text, numbers):
    assert english.people_mentioned(text) == numbers


@pytest.mark.parametrize(
    ("text", "wanted"),
    [
        ("Would eleven o'clock work?", at(8, 11)),
        ("At 11 a.m. please.", at(8, 11)),
        ("Can we do 3 p.m.?", at(8, 15)),
        ("Could we make it three o'clock?", at(8, 15)),
        ("At half past ten.", at(8, 10, 30)),
        ("Quarter to eleven would be better.", at(8, 10, 45)),
        ("At quarter past two.", at(8, 14, 15)),
        ("At ten thirty.", at(8, 10, 30)),
        ("At 10:30.", at(8, 10, 30)),
        ("At noon.", at(8, 12)),
        ("On Tuesday at eleven.", at(9, 11)),
        ("Yes, the 1 p.m. slot works.", at(8, 13)),
        ("Yes, the one o'clock slot works.", at(8, 13)),
        ("Tuesday.", at(9, 10)),
        ("Tomorrow at 2 p.m.", at(4, 14)),
        ("The day after tomorrow.", at(5, 10)),
        ("Not Monday, Tuesday would be better.", at(9, 10)),
        ("On March 12th.", at(12, 10)),
        ("On the 12th of March at nine.", at(12, 9)),
        ("On the twelfth of March.", at(12, 10)),
        ("12 March 2027 at 2pm.", at(12, 14)),
        ("Friday, March 12, 2027, 11 AM.", at(12, 11)),
        ("Wednesday next week.", at(10, 10)),
        ("Next week on Thursday at eleven.", at(11, 11)),
    ],
)
def test_a_named_time(text, wanted):
    assert english.read_time(text, CURRENT, TODAY) == NamedTime(wanted)


@pytest.mark.parametrize(
    "text",
    [
        "Tuesday or Thursday.",
        "On February 30th.",
        "On Tuesday, March 12th.",  # The twelfth is a Friday.
        "On the 12th.",
        "Sometime in April.",
        "Yes, May is good.",
        "Yes, June works.",
        "Wednesday the week after next.",
        "On March 9th or March 10th.",
        "At ten or at eleven.",
        "On 3/12.",
    ],
)
def test_an_unclear_time_is_never_guessed(text):
    assert english.read_time(text, CURRENT, TODAY) == NamedTime(None, unclear=True)


@pytest.mark.parametrize(
    "text", ["Yes, that works.", "Yes, that one works.", "Yes, you may book it.", ""]
)
def test_no_time_named(text):
    assert english.read_time(text, CURRENT, TODAY) == NamedTime()


@pytest.mark.parametrize(
    "text",
    [
        "Yes, next week.",
        "Yes, in the afternoon.",
        "Yes, at half past.",
        "Yes, the morning works.",
        "Yes, early.",
    ],
)
def test_a_loose_time_is_noticed(text):
    named = english.read_time(text, CURRENT, TODAY)
    assert english.leaves_time_open(text) or named.leftover or named.unclear


def test_the_appointment_is_spoken_in_full():
    assert english.slot_words(at(8, 10)) == (
        "Monday, 8 March 2027, at 10 a.m. Central European Time"
    )
    assert english.slot_words(at(8, 14, 30)) == (
        "Monday, 8 March 2027, at 2:30 p.m. Central European Time"
    )
    summer = dt.datetime(2027, 7, 1, 12, tzinfo=BERLIN)
    assert english.slot_words(summer) == (
        "Thursday, 1 July 2027, at 12 noon Central European Summer Time"
    )
    # What the assistant says must be understood as exactly that time when it is repeated.
    for slot in (at(8, 10), at(8, 14, 30)):
        assert english.read_time(english.slot_words(slot), CURRENT, TODAY).moment == slot
    assert english.price_words(790, 1040) == "7 euros 90 to 10 euros 40"
