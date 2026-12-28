"""Fixed rules for spoken German. The sentences are invented and not used by the application."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from engines.outreach_engine import german

TODAY = date(2027, 3, 1)  # A Monday.
CURRENT = datetime(2027, 3, 3, 10, tzinfo=ZoneInfo("Europe/Berlin"))  # Wednesday.


@pytest.mark.parametrize(
    "text",
    [
        "Nein danke.",
        "Wir haben kein Interesse.",
        "Daran haben wir überhaupt gar kein Interesse, tut mir leid.",
        "Bitte rufen Sie uns nicht mehr an!",
        "Melden Sie sich bitte nie wieder.",
        "Da sind wir nicht interessiert.",
        "Nehmen Sie uns von Ihrer Liste.",
        "Lassen Sie mich bitte in Ruhe.",
        "Ja, ja, aber wir haben keinen Bedarf.",
        "Kein Interesse, aber danke für den Anruf.",
        "Kein Interesse an Ihrem Angebot, aber schönen Tag noch.",
        "Kein Interesse an Lieferung, aber auch die Kantine wäre nicht gut.",
        "Kein Interesse an einer Kantine, aber rufen Sie uns nicht mehr an.",
        "Wir möchten nicht, dass Sie uns anrufen, wir haben kein Interesse.",
        "Wir möchten nicht, dass Sie uns anrufen.",
        "Kein Interesse an Ihrem Angebot, aber machen Sie es gut.",
    ],
)
def test_clear_refusals(text):
    assert german.is_refusal(text)


@pytest.mark.parametrize(
    "text",
    [
        "Wir haben eine Kantine.",
        "Das ist uns zu teuer.",
        "Nein, am Mittwoch geht es nicht.",
        "Es ist nicht so, dass wir kein Interesse haben.",
        "Das überlege ich mir in Ruhe.",
        "Nein danke, lieber am Donnerstag.",
        "Ich will nicht, dass Sie denken, wir hätten kein Interesse.",
        "Kein Interesse an einer Kantine, aber Lieferung wäre gut.",
        "Wir haben keinen Bedarf an Catering, aber Einzelgerichte finde ich interessant.",
        "",
    ],
)
def test_objections_and_other_statements_are_no_refusal(text):
    assert not german.is_refusal(text)


@pytest.mark.parametrize(
    "text",
    [
        "Ja.",
        "Ja, Mittwoch um zehn Uhr passt mir gut.",
        "Jawohl, so machen wir das.",
        "Ja, der Termin passt.",
        "Einverstanden.",
        "In Ordnung, abgemacht.",
        "Ja, gerne.",
        "Ja, okay.",
        "Ja, ok, passt.",
        "Ja, das klingt gut, danke.",
        "Ja, hört sich gut an.",
    ],
)
def test_a_clear_yes(text):
    assert german.confirms(text)


@pytest.mark.parametrize(
    "text",
    [
        "Okay.",
        "Ja, das liegt bei mir.",
        "Ja, wir haben eine Kantine.",
        "Ja, das bin ich.",
        "Hm.",
        "Ja?",
        "Ja, vielleicht.",
        "Ja, aber lieber nachmittags.",
        "Das passt nicht.",
        "Ja, wenn mein Chef zustimmt.",
        "Ja, ich überlege es mir noch.",
        "Nein, ja, ich weiß nicht.",
        "Ja, das müsste ich erst prüfen.",
        "Klingt gut, aber nicht am Mittwoch.",
        "Klingt nicht gut.",
        "Klingt gut.",
        "Die Suppe klingt gut.",
        "Ich esse gerne Pizza.",
    ],
)
def test_an_unsure_answer_is_not_a_yes(text):
    assert not german.confirms(text)


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("Etwa 85.", {85}),
        ("So fünfundachtzig Leute", {85}),
        ("hundertzwanzig", {120}),
        ("zweihundertfünfzig Personen", {250}),
        ("ungefähr 1.200", {1200}),
        ("60 Prozent, also neunzig", {90}),
        ("Eine Person mehr als 40", {40}),
        ("Um 12 Uhr sind alle da", set()),
        ("Das weiß ich nicht", set()),
        ("An drei Tagen im Büro", set()),
        ("80 Leute an drei Tagen", {80}),
        ("Zwei bis drei Tage pro Woche sind wir 45", {45}),
        ("Seit 12 Jahren sind wir hier, etwa fünfzig", {50}),
        ("60 Tagesgäste", {60}),
    ],
)
def test_people_mentioned(text, numbers):
    assert german.people_mentioned(text) == numbers


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Donnerstag wäre besser", (3, 4, 10, 0)),
        ("Geht auch 14 Uhr?", (3, 3, 14, 0)),
        ("Am Freitag um halb drei", (3, 5, 14, 30)),
        ("Montag um neun Uhr", (3, 8, 9, 0)),
        ("Morgen um 11 Uhr 15", (3, 2, 11, 15)),
        ("Nicht Mittwoch, lieber Freitag", (3, 5, 10, 0)),
        ("Am 9. März um 15:30 Uhr", (3, 9, 15, 30)),
        ("Mittwoch, 10 Uhr", (3, 3, 10, 0)),
    ],
)
def test_named_times(text, expected):
    month, day, hour, minute = expected
    wanted = datetime(2027, month, day, hour, minute, tzinfo=CURRENT.tzinfo)
    assert german.read_time(text, CURRENT, TODAY).moment == wanted


@pytest.mark.parametrize(
    "text",
    [
        "Ja, das passt",
        "Dienstag oder Donnerstag",
        "Guten Morgen",
        "Am 31. Februar",
        "Um halb null",
        "Um 25 Uhr",
    ],
)
def test_no_single_time_is_named(text):
    assert german.read_time(text, CURRENT, TODAY).moment is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ja, am 10.3. passt es", (2027, 3, 10, 10, 0)),  # A week later, also a Wednesday.
        ("Mittwoch, der 10. März", (2027, 3, 10, 10, 0)),
        ("Am 3.3.2028 bitte", (2028, 3, 3, 10, 0)),
        ("Am 3. März 2028 um 11 Uhr", (2028, 3, 3, 11, 0)),
        ("am 03.03.28", (2028, 3, 3, 10, 0)),
        ("Mittwoch, 3. März 2027, 10 Uhr", (2027, 3, 3, 10, 0)),
        ("Am 3. um 10 Uhr", (2027, 3, 3, 10, 0)),
        ("Nicht am 3.3., sondern am 10.3.", (2027, 3, 10, 10, 0)),
        ("Nicht um 10 Uhr, lieber um 14 Uhr", (2027, 3, 3, 14, 0)),
        ("Um 10.30 Uhr", (2027, 3, 3, 10, 30)),
        ("Um zehn Uhr dreißig", (2027, 3, 3, 10, 30)),
        ("Am 1. Februar", (2028, 2, 1, 10, 0)),  # Already over this year.
        ("Am 2. März 2026", (2026, 3, 2, 10, 0)),  # Kept as said. It cannot be booked.
    ],
)
def test_calendar_dates_are_taken_literally(text, expected):
    wanted = datetime(*expected, tzinfo=CURRENT.tzinfo)
    assert german.read_time(text, CURRENT, TODAY) == german.NamedTime(wanted)


@pytest.mark.parametrize(
    "text",
    [
        "Am 31. Februar",
        "Am 12.13.",
        "Donnerstag, der 3. März",  # The third is a Wednesday.
        "Mittwoch, der 3. März 2028",  # In 2028 it is a Friday.
        "Am 3.3. oder am 10.3.",
        "Am 3. März 2027 oder 2028",
        "Morgen, am 10. März",
        "Am 17.",
        "Irgendwann im April",
        "Um 10 oder 11 Uhr, also 10 Uhr oder 11 Uhr",
    ],
)
def test_invalid_conflicting_or_ambiguous_dates_are_unclear(text):
    assert german.read_time(text, CURRENT, TODAY) == german.NamedTime(None, unclear=True)


@pytest.mark.parametrize("text", ["Ja, 2028 passt es", "Ja, 3/3/2028", "Ja, 2028-03-03", "Ja, 11"])
def test_numbers_that_were_not_understood_are_reported(text):
    assert german.read_time(text, CURRENT, TODAY).leftover


@pytest.mark.parametrize(
    "text",
    [
        "Ich möchte nicht aufgezeichnet werden.",
        "Ich will nicht aufgenommen werden!",
        "Das soll nicht mitgeschnitten werden.",
        "Bitte zeichnen Sie das nicht auf.",
        "Nehmen Sie das bitte nicht auf!",
        "Stoppen Sie die Aufnahme.",
        "Ich möchte nicht, dass Sie das aufzeichnen.",
        "Schalten Sie die Aufnahme bitte ab.",
        "Machen Sie die Aufnahme aus.",
        "Bitte die Aufzeichnung abschalten.",
        "Ich widerrufe meine Zustimmung.",
        "Ich widerrufe meine Zustimmung zur Aufzeichnung.",
        "Ich ziehe meine Einwilligung zurück.",
        "Kein Interesse, ich widerrufe meine Einwilligung.",
        "Kein Problem, aber löschen Sie die Aufnahme.",
    ],
)
def test_a_withdrawn_consent_is_heard_in_every_form(text):
    assert german.withdraws_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Mit der Aufnahme habe ich kein Problem.",
        "Gegen die Aufnahme habe ich nichts dagegen.",
        "Die Aufnahme stört mich nicht.",
        "Von mir aus ist die Aufnahme okay.",
        "Kann ich den Vertrag später widerrufen?",
        "Das nehmen wir nicht auf die leichte Schulter.",
        "Wir nehmen keine Bestellungen an.",
        "Nehmen Sie das auf?",
        "Wir haben keine Kantine.",
    ],
)
def test_other_statements_do_not_withdraw_consent(text):
    assert not german.withdraws_recording(text)


def test_days_of_presence_are_not_people():
    assert german.people_mentioned("An drei von fünf Tagen sind wir im Büro.") == set()
    assert german.people_mentioned("An drei von fünf Tagen sind 40 Leute da.") == {40}
