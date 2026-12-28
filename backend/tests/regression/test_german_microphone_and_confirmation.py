"""German statements that ended, recorded or booked something other than what was said."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from engines.outreach_engine import german

TODAY = dt.date(2027, 3, 3)  # A Wednesday.
CURRENT = dt.datetime(2027, 3, 8, 10, tzinfo=ZoneInfo("Europe/Berlin"))


@pytest.mark.parametrize(
    "text",
    [
        "Machen Sie das Mikrofon aus.",
        "Schalten Sie bitte das Mikrofon ab.",
        "Bitte das Mikrofon ausschalten.",
        "Mikrofon aus!",
        "Können Sie das Mikro ausmachen?",
    ],
)
def test_switching_the_microphone_off_ends_the_recording(text):
    assert german.withdraws_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Bitte machen Sie das Mikrofon nicht aus.",
        "Ohne Zustimmung der Geschäftsführung geht das nicht.",
        "Nicht ohne die Erlaubnis vom Betriebsrat.",
    ],
)
def test_other_statements_keep_the_call_going(text):
    assert not german.withdraws_recording(text)
    assert not german.doubts_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Bitte legen Sie nicht auf.",
        "Legen Sie nicht auf!",
        "Bitte nicht auflegen.",
        "Beenden Sie das Gespräch bitte nicht.",
        "Bleiben Sie bitte dran.",
    ],
)
def test_please_do_not_hang_up_is_no_refusal(text):
    assert not german.is_refusal(text)
    assert german.after_wish_to_stay(text) == ""


def test_a_reassurance_about_the_call_does_not_hide_an_objection():
    text = "Der Anruf stört mich nicht, aber die Aufnahme ist mir unangenehm."
    assert german.doubts_recording(text)


def test_hanging_up_is_still_a_refusal():
    for text in ("Ich lege jetzt auf.", "Beenden Sie bitte das Gespräch."):
        assert german.is_refusal(text)
        assert german.after_wish_to_stay(text) is None
    rest = german.after_wish_to_stay("Legen Sie nicht auf, wir sind neunzig Leute.")
    assert rest and "neunzig" in rest


def test_a_half_named_time_is_open():
    assert german.leaves_time_open("Ja, um halb passt es.")
    assert not german.leaves_time_open("Ja, um halb elf passt es.")


def test_half_past_twelve_is_noon_and_next_week_is_next_week():
    noon = german.read_time("Um halb eins.", CURRENT, TODAY).moment
    assert noon and (noon.hour, noon.minute) == (12, 30)
    later = german.read_time("Nächste Woche Mittwoch.", CURRENT, TODAY).moment
    assert later and later.date() == dt.date(2027, 3, 10)


def test_years_and_prices_are_no_people():
    assert german.people_mentioned("Seit 2019 sind wir 45 Leute.") == {45}
    assert german.people_mentioned("Zehn Euro pro Essen.") == set()
