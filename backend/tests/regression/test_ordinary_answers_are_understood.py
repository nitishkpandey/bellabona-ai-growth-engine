"""Ordinary answers that the practice call misread in the review of 30 December 2026."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from engines.outreach_engine import english, german
from tests.integration.test_voice_calls import private_folder, talk  # noqa: F401

RULES = {"de": german, "en": english}
BERLIN = ZoneInfo("Europe/Berlin")

# Turning down one thing, or saying what the office no longer has, does not end the call.
NOT_REFUSED = [
    ("de", "Eine Kantine bieten wir nicht mehr an."),
    ("de", "Frühstück bieten wir seit dem Umzug nicht mehr an."),
    ("de", "Kein Bedarf für Frühstück, nur für Mittag."),
    ("de", "Wir haben kein Interesse an Obstkörben, sondern nur an warmem Essen."),
    ("de", "Das Essen kommt bei uns nicht mehr warm an."),
    ("en", "We don't offer a canteen any more."),
    ("en", "We have no need for breakfast, only for lunch."),
    ("en", "No interest in fruit baskets, just in hot meals."),
]
REFUSED = [
    ("de", "Rufen Sie uns bitte nicht mehr an."),
    ("de", "Bitte rufen Sie hier nie wieder an."),
    ("de", "Wir möchten nicht mehr angerufen werden."),
    ("de", "Rufen Sie uns bitte in Zukunft nicht mehr an."),
    ("de", "Rufen Sie mich auf dieser Nummer bitte nicht mehr an."),
    ("de", "Sprechen Sie uns nicht mehr an."),
    ("de", "Schreiben Sie uns nie wieder an."),
    ("de", "Bieten Sie uns so etwas bitte nicht mehr an."),
    ("de", "Kein Bedarf für so etwas."),
    ("de", "Kein Interesse an Ihrem Angebot, diese Nummer ist nur für Kunden."),
    ("de", "Kein Interesse an Ihrem Angebot, nur für den Fall."),
    (
        "de",
        "Kein Interesse an Werbung, bitte rufen Sie nicht mehr an, die Nummer ist nur für Notfälle",
    ),
    ("de", "Kein Interesse an Ihrem Angebot, ich bin nur für die Technik zuständig."),
    ("de", "Kein Bedarf für so etwas, wir sind nur am Wochenende hier."),
    ("de", "Kein Bedarf für Essen wir sind nur am Wochenende hier"),
    ("de", "Rufen Sie mich, bitte, nicht mehr an."),
    ("en", "We have no interest in this, I'm just in a meeting."),
    ("en", "No interest in lunch I'm just in a meeting"),
    ("en", "We're not interested in your offer, this line is only for customers."),
    ("en", "Not interested in ads, please don't call again, this line is only for customers."),
    ("de", "Kein Bedarf, nur keine Umstände."),
    ("de", "Kein Interesse an Ihrem Angebot."),
    ("en", "We have no need for this."),
    ("en", "No interest in your offer."),
    ("en", "We have no need for it, just leave us alone."),
]
# The question is how many people are on site on a normal day.
PEOPLE = [
    ("en", "Two offices.", set()),
    ("en", "We have three locations and 80 people here.", {80}),
    ("en", "Two big floors, about sixty people.", {60}),
    ("en", "120 people in two offices.", {120}),
    ("en", "40 office workers.", {40}),
    ("en", "120, 40 of them work from home.", {80}),
    ("en", "A hundred and twenty people, forty of whom are at home.", {80}),
    ("en", "120, of them 80 in the office and 40 at home.", {80}),
    ("en", "120, 80 of them on site.", {80}),
    ("en", "We are 120, 40 work from home.", set()),  # Together or besides? Asked again.
    ("en", "120, 30 percent of them work from home.", set()),
    ("en", "40 people work from home.", set()),
    ("en", "40 people and nobody works from home.", {40}),
    ("en", "We are 120, all on site.", {120}),
    ("en", "120, two thirds of them work from home.", set()),
    ("en", "We are 120, 30 percent work from home.", set()),
    ("en", "120, half of them work from home.", set()),
    ("en", "120, most of them work from home.", set()),
    ("en", "60 people in the office, including the managers, and 40 work from home.", {60}),
    ("en", "Three floors with 30 people each.", set()),
    ("en", "120, 40 of them are not in the office.", {80}),
    ("en", "120, 40 of them aren't on site.", {80}),
    ("en", "40 are not in the office.", set()),
    ("de", "120, davon zwei Drittel im Homeoffice.", set()),
    ("de", "120, davon ein Drittel im Homeoffice.", set()),
    ("de", "Wir sind 120, 30 Prozent arbeiten im Homeoffice.", set()),
    ("de", "120, davon die Hälfte im Homeoffice.", set()),
    ("de", "120, die meisten im Homeoffice.", set()),
    ("de", "80 Leute im Büro, darunter die Geschäftsführung, und 40 im Homeoffice.", {80}),
    ("de", "Drei Etagen mit je 30 Leuten.", set()),
    ("de", "Zwei Schichten mit jeweils 40 Leuten.", set()),
    ("de", "120, davon sind 40 nicht im Büro.", {80}),
    ("de", "40 sind nicht im Büro.", set()),
    ("de", "120, darunter 40 im Homeoffice.", {80}),
    ("de", "Zwei Standorte.", set()),
    ("de", "Wir haben drei Etagen und 80 Leute.", {80}),
    ("de", "Zwei verschiedene Gebäude, etwa sechzig Personen.", {60}),
    ("de", "120 Leute in zwei Büros.", {120}),
    ("de", "80 essen hier jeden Mittag.", {80}),
    ("de", "120, davon 40 im Homeoffice.", {80}),
    ("de", "Hundertzwanzig, davon arbeiten vierzig von zu Hause.", {80}),
    ("de", "120, davon 80 im Büro und 40 im Homeoffice.", {80}),
    ("de", "120, davon sind 80 vor Ort.", {80}),
    ("de", "Wir sind 120, 40 arbeiten im Homeoffice.", set()),
    ("de", "120, davon 30 Prozent im Homeoffice.", set()),
    ("de", "40 Leute und niemand im Homeoffice.", {40}),
    ("de", "Wir sind 120, alle vor Ort.", {120}),
]


@pytest.mark.parametrize("language, text", NOT_REFUSED)
def test_turning_down_one_thing_is_no_refusal(language, text):
    assert not RULES[language].is_refusal(text)


@pytest.mark.parametrize("language, text", REFUSED)
def test_a_refusal_still_counts(language, text):
    assert RULES[language].is_refusal(text)


@pytest.mark.parametrize("language, text, people", PEOPLE)
def test_only_people_on_site_are_counted(language, text, people):
    assert RULES[language].people_mentioned(text) == people


@pytest.mark.parametrize(
    "text, wanted",
    [
        ("Tuesday at half two", (14, 30)),
        ("Could we do half nine on Tuesday?", (9, 30)),
        ("Tuesday at half past two", (14, 30)),
        ("Tuesday, half eleven would be fine.", (11, 30)),
    ],
)
def test_half_two_is_half_past_two(text, wanted):
    """British English. German "halb zwei" is an hour earlier. The agent repeats the time."""
    tuesday = dt.datetime(2027, 1, 12, 10, 0, tzinfo=BERLIN)
    named = english.read_time(text, tuesday, dt.date(2027, 1, 7))
    assert named.moment == tuesday.replace(hour=wanted[0], minute=wanted[1])


@pytest.mark.parametrize("text", ["Tuesday after half two", "not before half past two"])
def test_a_limit_with_half_is_no_appointment(text):
    tuesday = dt.datetime(2027, 1, 12, 10, 0, tzinfo=BERLIN)
    assert english.read_time(text, tuesday, dt.date(2027, 1, 7)).moment is None


def test_half_an_hour_is_no_time_of_day():
    tuesday = dt.datetime(2027, 1, 12, 10, 0, tzinfo=BERLIN)
    assert english.read_time("Half an hour is enough.", tuesday, dt.date(2027, 1, 7)).moment is None


@pytest.mark.parametrize(
    "language, text, gone",
    [
        ("de", "Eine Kantine bieten wir nicht mehr an.", True),
        ("de", "Wir haben keine Kantine mehr.", True),
        ("de", "Die Kantine ist seit Mai geschlossen.", True),
        ("de", "Eine eigene Kantine haben wir leider nicht.", True),
        ("de", "Die Kantine wurde abgeschafft.", True),
        ("de", "In der Kantine gibt es nicht genug Plätze.", False),
        ("de", "In unserer Kantine haben wir nicht genug Platz.", False),
        ("de", "In der Kantine gibt es das nicht.", False),
        ("de", "Die Kantine betreiben wir nicht selbst.", False),
        ("de", "Die Kantine ist ab 14 Uhr geschlossen.", False),
        ("de", "Die Kantine hat am Wochenende geschlossen.", False),
        ("de", "Wir haben eine Kantine.", False),
        ("de", "Unsere Kantine ist nicht gut.", False),
        ("de", "Die Kantine reicht nicht mehr.", False),
        ("de", "Die Kantine ist freitags geschlossen.", False),
        ("de", "Wir haben eine Kantine, aber nicht genug Plätze.", False),
        ("en", "We don't have a canteen any more.", True),
        ("en", "The canteen was closed in May.", True),
        ("en", "We no longer have our own canteen.", True),
        ("en", "Our canteen is gone.", True),
        ("en", "We don't run our own canteen, a caterer runs it for us.", False),
        ("en", "The canteen is closed in August.", False),
        ("en", "The canteen is closed today.", False),
        ("en", "We already have a canteen.", False),
        ("en", "Our canteen isn't good.", False),
        ("en", "People don't like our canteen.", False),
        ("en", "The canteen is closed on Fridays.", False),
        ("en", "We have a canteen, but not enough seats.", False),
    ],
)
def test_a_canteen_that_is_gone_is_none(language, text, gone):
    assert RULES[language].has_no_canteen(text) is gone


@pytest.mark.django_db
def test_a_canteen_that_is_gone_is_no_objection(talk):  # noqa: F811
    """The real model reads a canteen into this sentence."""
    talk.agree()
    talk.say("Etwa 80 Leute.", "answer", attendance=80)
    reply = talk.say("Eine Kantine bieten wir nicht mehr an.", "answer has_canteen")
    assert "Sie haben schon eine Kantine" not in reply
    assert (talk.call.state["lunch"], talk.call.state["objections"]) == ("nothing", {})
    assert talk.call.outcome == "open"


@pytest.mark.django_db
def test_people_at_home_are_not_saved_as_on_site(talk):  # noqa: F811
    """The model only repeats the larger number."""
    talk.agree()
    talk.say("120, davon 40 im Homeoffice.", "answer", attendance=120)
    assert talk.call.state["attendance"] == 80


@pytest.mark.django_db
def test_offices_are_not_saved_as_people(talk):  # noqa: F811
    talk.agree()
    talk.say("Zwei Standorte.", "answer", attendance=2)
    assert (talk.call.state["attendance"], talk.call.outcome) == (None, "open")
