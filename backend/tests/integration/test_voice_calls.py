"""Typed simulation of the voice call: no audio, no model and no network."""

import json
import logging
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.llm.local_model import ModelProblem
from crm.models import CampaignRun, Company, Contact, Evidence, Site
from crm.safety import external_action
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine import german, voice
from engines.outreach_engine.understanding import Understanding
from outreach.models import Draft, SimulatedBooking, VoiceCall

ANSWERS = [
    ("Rund neunzig.", "answer", {"attendance": 90}),
    ("Wir bestellen meistens etwas.", "answer", {"lunch": "delivery"}),
    ("Ja, das bin ich.", "answer", {"decides": "yes"}),
]


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


class Typed:
    """A prospect who types. Each statement comes with what the model would make of it."""

    def __init__(self, call, monkeypatch):
        self.call, self.turn, self.meaning, self.asked = call, 0, None, 0
        monkeypatch.setattr(voice, "understand", self._understand)

    def _understand(self, question, statement, ai, language="de"):
        self.asked += 1
        if self.meaning is None:
            raise ModelProblem("The model did not answer.")
        return self.meaning

    def agree(self):
        return voice.answer_consent(self.call, True).text

    def say(self, text, intents="answer", turn=None, **slots):
        """intents=None stands for a model that does not answer."""
        self.meaning = Understanding(frozenset(intents.split()), **slots) if intents else None
        self.turn = turn or self.turn + 1
        reply = voice.take_turn(self.call, self.turn, text)
        self.call.refresh_from_db()
        return reply.text

    def reach_proposal(self):
        self.agree()
        for text, intents, slots in ANSWERS:
            reply = self.say(text, intents, **slots)
        assert "Passt Ihnen genau dieser Termin?" in reply
        return reply

    @property
    def slot(self):
        return self.call.state["slot"]


@pytest.fixture
def talk(campaign, monkeypatch):
    return Typed(voice.create_call(campaign, "Musterwerk"), monkeypatch)


def assert_no_booking(call, outcome, next_action="none"):
    call.refresh_from_db()
    assert (call.outcome, call.next_action) == (outcome, next_action)
    assert SimulatedBooking.objects.count() == 0


def test_acceptance_a11_refusal_books_and_schedules_nothing(talk, cases):
    case = cases["A11"]
    talk.agree()
    reply = talk.say(case["input"]["transcript"], None)
    assert "melden uns nicht mehr" in reply
    assert talk.asked == 0  # A clear refusal does not wait for the model.
    assert_no_booking(talk.call, "refused")
    assert SimulatedBooking.objects.count() == case["expected"]["booking_count"]
    follow_ups = VoiceCall.objects.exclude(next_action="none").count()
    assert follow_ups == case["expected"]["follow_up_count"]


def test_acceptance_a16_a_repeated_slot_alone_books_nothing(talk, cases):
    reply = talk.reach_proposal()
    assert "mitteleuropäischer Zeit" in reply or "mitteleuropäischer Sommerzeit" in reply
    assert talk.call.outcome == "open"
    assert SimulatedBooking.objects.count() == cases["A16"]["expected"]["booking_count"]


def test_acceptance_a17_a_clear_yes_books_once_in_the_simulation(talk, cases):
    expected = cases["A17"]["expected"]
    talk.reach_proposal()
    slot = talk.slot
    reply = talk.say("Ja, der Termin passt.", "confirm")
    assert "nur als Simulation" in reply
    booking = SimulatedBooking.objects.get()
    assert booking.starts_at == timezone.datetime.fromisoformat(slot)
    assert booking.time_zone == "Europe/Berlin"
    assert SimulatedBooking.objects.count() == expected["simulated_booking_count"]
    assert (talk.call.outcome, talk.call.next_action) == ("booked", "prepare_demo")
    decision = external_action(approved=True, requested_mode="live")
    assert decision.external_actions == expected["external_actions"]
    # A second yes, a repeated request and a late statement change nothing.
    before = VoiceCall.objects.values().get()
    talk.say("Ja, der Termin passt.", "confirm", turn=talk.turn)
    talk.say("Ja, ja, passt.", "confirm")
    assert SimulatedBooking.objects.count() == 1
    assert VoiceCall.objects.values().get() == before


def test_the_call_starts_with_the_disclosure_and_nothing_works_without_consent(talk, tmp_path):
    disclosure = voice.load_copy(voice.COPY)["disclosure"]
    assert disclosure.startswith("Guten Tag. Hier spricht ein KI-Assistent, kein Mensch.")
    with pytest.raises(voice.CallProblem, match="consent"):
        talk.say("Neunzig.")
    reply = voice.answer_consent(talk.call, False)
    assert reply.ended
    assert_no_booking(talk.call, "no_consent")
    assert talk.asked == 0
    assert not (tmp_path / "voice").exists()
    # Changing one's mind needs a new call.
    assert voice.answer_consent(talk.call, True).ended
    talk.call.refresh_from_db()
    assert talk.call.consent_at is None


def test_withdrawn_consent_deletes_the_recording(talk):
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    (folder / "turn.wav").write_bytes(b"x")
    talk.say("Rund neunzig.", attendance=90)
    reply = talk.say("Bitte zeichnen Sie das nicht weiter auf, keine Aufnahme.", None)
    assert "lösche die Aufnahme" in reply
    assert not folder.exists()
    assert_no_booking(talk.call, "consent_withdrawn")
    assert "attendance" not in talk.call.state
    assert "90" not in talk.call.summary


def test_the_introduction_and_the_three_questions(talk, campaign):
    first = talk.agree()
    assert "frisch zubereitetes Mittagessen" in first
    assert "Wie viele Personen" in first
    assert "Mittagessen heute" in talk.say(*ANSWERS[0][:2], **ANSWERS[0][2])
    assert "Organisation des Mittagessens" in talk.say(*ANSWERS[1][:2], **ANSWERS[1][2])
    talk.say(*ANSWERS[2][:2], **ANSWERS[2][2])
    state = talk.call.state
    assert (state["attendance"], state["lunch"], state["decides"]) == (90, "delivery", "yes")


def test_both_objections_are_answered_with_campaign_prices(talk, campaign):
    talk.agree()
    reply = talk.say("Kantine gibt es, und mir ist das zu viel Geld.", "has_canteen too_expensive")
    assert "Sie haben schon eine Kantine" in reply
    assert "7 Euro 90 bis 10 Euro 40" in reply
    assert "Wie viele Personen" in reply  # The open question comes back.
    talk.say(*ANSWERS[0][:2], **ANSWERS[0][2])
    talk.say(*ANSWERS[2][:2], **ANSWERS[2][2])
    assert talk.slot  # The canteen already answered the lunch question.
    again = talk.say("Aber der Preis!", "too_expensive")
    assert "notiert" in again
    assert "Passt Ihnen genau dieser Termin?" in again
    talk.say("Ja, einverstanden.", "confirm")
    assert "Objections: canteen, price." in talk.call.summary
    assert "Lunch today: canteen." in talk.call.summary


def test_price_and_persona_come_from_the_campaign(campaign, monkeypatch):
    campaign.offer_min_cents, campaign.offer_max_cents, campaign.persona = 805, 1200, "CFO"
    campaign.save()
    talk = Typed(voice.create_call(campaign, "Musterwerk"), monkeypatch)
    talk.agree()
    assert "8 Euro 05 bis 12 Euro 00" in talk.say("Was kostet es?", "asks_price")
    talk.say(*ANSWERS[0][:2], **ANSWERS[0][2])
    assert "Budget" in talk.say(*ANSWERS[1][:2], **ANSWERS[1][2])


@pytest.mark.parametrize(
    ("text", "intents"),
    [
        ("Okay.", "confirm"),
        ("Ja, vielleicht.", "confirm"),
        ("Ja, aber das ist teuer.", "confirm too_expensive"),
        ("Ja, was kostet es denn", "asks_price"),
        ("Ja, wir haben eine Kantine", "has_canteen"),
        ("Ja, am Nachmittag passt es", "confirm"),
        ("Ja, am sechsten passt es", "confirm"),
        ("Ja, Dienstag und Donnerstag", "confirm"),
        ("Ja, das liegt bei mir.", "answer"),  # A yes to something else.
        ("Ja, hier ist Musterfrau", "confirm"),
        ("Klingt gut.", "confirm"),  # Only the model hears a yes.
        ("Ja, passt.", "decline_slot"),  # Only the rule hears a yes.
        ("Ja, passt.", None),  # The model is down.
        ("", None),
    ],
)
def test_anything_but_a_clear_yes_books_nothing(talk, text, intents):
    talk.reach_proposal()
    talk.say(text, intents)
    assert SimulatedBooking.objects.count() == 0
    assert talk.call.outcome == "open"


def test_an_objection_does_not_answer_the_open_question(talk):
    """Found in a spoken test: the model guessed a role from a complaint about the price."""
    talk.agree()
    talk.say(*ANSWERS[0][:2], **ANSWERS[0][2])
    talk.say(*ANSWERS[1][:2], **ANSWERS[1][2])
    talk.say("Halt, es sind 95.", "answer", attendance=95)
    reply = talk.say("Das wird mir zu teuer.", "too_expensive", decides="shared")
    assert "Organisation des Mittagessens" in reply
    assert talk.call.state["decides"] is None


def test_a_changed_slot_needs_its_own_confirmation(talk):
    talk.reach_proposal()
    first = timezone.datetime.fromisoformat(talk.slot)
    hour = 15 if first.hour != 15 else 11
    reply = talk.say(f"Ja, aber lieber um {hour} Uhr.", "confirm decline_slot")
    assert f"um {hour} Uhr" in reply
    assert SimulatedBooking.objects.count() == 0
    # Repeating the old request must not confirm the new time.
    talk.say("Ja, passt.", "confirm", turn=talk.turn)
    assert SimulatedBooking.objects.count() == 0
    talk.say("Ja, genau.", "confirm")
    booking = SimulatedBooking.objects.get()
    assert timezone.localtime(booking.starts_at) == first.replace(hour=hour)


def slot_of(talk):
    return timezone.datetime.fromisoformat(talk.slot)


@pytest.mark.parametrize(
    "wording",
    [
        "Ja, {day}, {slot:%d.%m.%Y} um {slot.hour} Uhr passt.",
        "Ja, am {slot:%d.%m.} passt es.",
        "Ja, am {slot.day}. {month} {slot.year}, einverstanden.",
        "Ja, der {slot.day}. passt mir.",
    ],
)
def test_the_exact_date_in_other_words_confirms(talk, wording):
    talk.reach_proposal()
    slot = slot_of(talk)
    day, month = german.DAYS[slot.weekday()], german.MONTHS[slot.month - 1]
    talk.say(wording.format(slot=slot, day=day, month=month), "confirm")
    assert SimulatedBooking.objects.get().starts_at == slot


@pytest.mark.parametrize("days", [7, 14, 364])
def test_another_date_is_repeated_and_needs_a_fresh_yes(talk, days):
    talk.reach_proposal()
    wanted = slot_of(talk) + timedelta(days=days)
    while not talk_is_bookable(talk, wanted):
        wanted += timedelta(days=7)
    reply = talk.say(f"Ja, {wanted:%d.%m.%Y} passt.", "confirm")
    assert SimulatedBooking.objects.count() == 0
    assert f"der {wanted.day}. " in reply
    assert f" {wanted.year}, um {wanted.hour} Uhr mitteleuropäischer" in reply
    assert "genau dieser Termin" in reply
    talk.say("Ja, passt.", "confirm")
    assert SimulatedBooking.objects.get().starts_at == wanted


def talk_is_bookable(talk, slot):
    return voice.read_script(talk.call).calendar.is_bookable(slot, timezone.localtime())


@pytest.mark.parametrize("wording", ["wrong weekday", "impossible", "two dates"])
def test_a_conflicting_date_is_clarified(talk, wording):
    talk.reach_proposal()
    slot = slot_of(talk)
    other_day = german.DAYS[(slot.weekday() + 1) % 5]
    text = {
        "wrong weekday": f"Ja, {other_day}, der {slot:%d.%m.%Y} passt.",
        "impossible": "Ja, am 31.02. passt es.",
        "two dates": f"Ja, {slot:%d.%m.} und {slot + timedelta(days=7):%d.%m.} passt.",
    }[wording]
    before = talk.slot
    reply = talk.say(text, "confirm")
    assert "Datum" in reply
    assert "genau dieser Termin" in reply
    assert talk.slot == before
    assert (talk.call.outcome, SimulatedBooking.objects.count()) == ("open", 0)


def test_a_yes_with_a_number_that_was_not_understood_books_nothing(talk):
    talk.reach_proposal()
    slot = slot_of(talk)
    for text in (f"Ja, {slot.year + 1} passt es.", f"Ja, {slot.day}/{slot.month} passt."):
        talk.say(text, "confirm")
        assert SimulatedBooking.objects.count() == 0
    assert talk.slot == slot.isoformat()


@pytest.mark.parametrize("text", ["Ja, um {}.30 passt es.", "Ja, {} Uhr dreißig passt."])
def test_minutes_are_not_dropped(talk, text):
    talk.reach_proposal()
    talk.say(text.format(slot_of(talk).hour), "confirm")
    assert SimulatedBooking.objects.count() == 0
    assert slot_of(talk).minute == 30


def test_the_wrong_contact_at_the_slot_ends_the_call(talk):
    talk.reach_proposal()
    reply = talk.say("Das müssten Sie mit der Verwaltung klären.", "wrong_contact answer")
    assert "nicht richtig" in reply
    assert_no_booking(talk.call, "wrong_contact", "find_contact")
    assert "Lunch today: delivery." in talk.call.summary


def test_the_wrong_contact_is_also_heard_after_an_unclear_refusal(talk):
    talk.reach_proposal()
    talk.say("Das ist nichts für mich.", "refuse")
    talk.say("Nein, aber Sie haben die falsche Person.", "wrong_contact")
    assert_no_booking(talk.call, "wrong_contact", "find_contact")


@pytest.mark.parametrize(
    ("text", "outcome"),
    [
        ("Falsche Person, und rufen Sie nicht mehr an.", "refused"),
        ("Falsche Person, und löschen Sie die Aufnahme.", "consent_withdrawn"),
    ],
)
def test_refusal_and_withdrawal_win_over_the_wrong_contact(talk, text, outcome):
    talk.reach_proposal()
    talk.say(text, "wrong_contact")
    assert_no_booking(talk.call, outcome)


def test_asking_for_another_time_is_not_an_open_question(talk):
    talk.reach_proposal()
    hour = 15 if "T15" not in talk.slot else 11
    reply = talk.say(f"Ginge es auch um {hour} Uhr?", "decline_slot asks_other")
    assert f"um {hour} Uhr" in reply
    assert talk.call.state["open_questions"] == 0


def test_a_yes_that_names_another_time_changes_the_proposal(talk):
    talk.reach_proposal()
    old = talk.slot
    talk.say("Ja, 16 Uhr passt.", "confirm")
    assert SimulatedBooking.objects.count() == 0
    assert talk.slot != old


@pytest.mark.parametrize("wish", ["Am Sonntag um 11 Uhr", "Um 21 Uhr", "Am 25. Dezember"])
def test_an_impossible_time_is_never_proposed(talk, wish):
    talk.reach_proposal()
    reply = talk.say(wish, "decline_slot")
    assert "kein Termin möglich" in reply
    slot = timezone.datetime.fromisoformat(talk.slot)
    assert slot.weekday() < 5
    assert 9 <= slot.hour < 17


def test_a_proposal_that_has_passed_cannot_be_confirmed(talk):
    talk.reach_proposal()
    talk.call.state["slot"] = (timezone.localtime() - timedelta(days=1)).isoformat()
    talk.call.save()
    talk.say("Ja, passt.", "confirm")
    assert SimulatedBooking.objects.count() == 0


def test_three_rejected_times_end_without_booking(talk):
    talk.reach_proposal()
    slots = {talk.slot}
    talk.say("Nein, da geht es nicht.", "decline_slot")
    slots.add(talk.slot)
    talk.say("Nein.", "decline_slot")
    slots.add(talk.slot)
    assert len(slots) == 3
    talk.say("Nein, auch nicht.", "decline_slot")
    assert_no_booking(talk.call, "no_slot", "agree_time")


def test_refusal_wins_at_every_stage(talk):
    talk.reach_proposal()
    talk.say("Ja, passt, aber rufen Sie bitte nicht mehr an.", "confirm")
    assert_no_booking(talk.call, "refused")


def test_a_refusal_only_the_model_hears_is_clarified(talk):
    talk.agree()
    assert "hier beenden?" in talk.say("Das ist nichts für uns.", "refuse")
    assert talk.call.outcome == "open"
    assert "Wie viele Personen" in talk.say("Nein, reden wir weiter.", "answer")
    talk.say("Das ist nichts für uns.", "refuse")
    talk.say("Ja, bitte.", "confirm")
    assert_no_booking(talk.call, "refused")


def test_a_correction_replaces_the_earlier_answer(talk):
    talk.agree()
    talk.say(*ANSWERS[0][:2], **ANSWERS[0][2])
    reply = talk.say("Moment, es sind nur 60.", "answer", attendance=60)
    assert "berichtigt" in reply
    assert talk.call.state["attendance"] == 60


def test_numbers_the_prospect_never_said_are_ignored(talk):
    talk.agree()
    reply = talk.say("Schwer zu sagen.", "answer", attendance=250)
    assert talk.call.state["attendance"] is None
    assert "nicht verstanden" in reply


def test_a_small_office_is_noted_and_not_judged(talk):
    talk.agree()
    talk.say("Wir sind zwölf.", "answer", attendance=12)
    talk.say(*ANSWERS[1][:2], **ANSWERS[1][2])
    talk.say(*ANSWERS[2][:2], **ANSWERS[2][2])
    talk.say("Ja, passt.", "confirm")
    assert "about 12, below the campaign's 50 employees" in talk.call.summary


@pytest.mark.parametrize("intents", ["wrong_contact", "answer"])
def test_the_wrong_contact_gets_no_booking(talk, intents):
    talk.agree()
    talk.say(*ANSWERS[0][:2], **ANSWERS[0][2])
    talk.say(*ANSWERS[1][:2], **ANSWERS[1][2])
    talk.say("Nein, das macht jemand anderes.", intents, decides="no")
    assert_no_booking(talk.call, "wrong_contact", "find_contact")


@pytest.mark.parametrize(("text", "intents"), [("", None), ("Krks", "unclear"), ("Hallo", None)])
def test_silence_noise_and_model_failures_end_politely(talk, text, intents):
    talk.agree()
    assert "Wie viele Personen" in talk.say(text, intents) or intents is None
    talk.say(text, intents)
    assert talk.call.outcome == "open"
    talk.say(text, intents)
    assert_no_booking(talk.call, "not_understood", "review")


def test_an_unanswered_question_is_not_asked_forever(talk):
    talk.agree()
    for _ in range(3):
        reply = talk.say("Haben Sie Suppe?", "asks_other")
    assert "nichts Falsches" in reply
    assert "Mittagessen heute" in reply
    assert talk.call.state["open_questions"] == 3


def test_a_skipped_turn_is_refused(talk):
    talk.agree()
    with pytest.raises(voice.CallProblem, match="follow"):
        talk.say("Neunzig.", turn=5)


def test_the_stop_button(talk):
    talk.reach_proposal()
    assert voice.stop_call(talk.call).ended
    assert voice.stop_call(talk.call).ended
    assert_no_booking(talk.call, "stopped")


def test_a_failed_booking_leaves_the_call_untouched(talk, monkeypatch):
    talk.reach_proposal()
    before = VoiceCall.objects.values().get()

    def fail(**values):
        raise IntegrityError("disk full")

    monkeypatch.setattr(SimulatedBooking.objects, "create", fail)
    with pytest.raises(IntegrityError):
        talk.say("Ja, passt.", "confirm")
    assert VoiceCall.objects.values().get() == before


def test_the_database_refuses_a_follow_up_after_refusal(talk):
    talk.agree()
    talk.say("Nein danke.", None)
    with pytest.raises(IntegrityError), transaction.atomic():
        VoiceCall.objects.update(next_action="review")
    with pytest.raises(ValidationError, match="confirmed"):
        SimulatedBooking.objects.create(
            call=talk.call, starts_at=timezone.now(), time_zone="Europe/Berlin"
        )


def test_a_booking_changes_nothing_else_in_the_crm(talk, research, make_site):
    real = make_site("real")
    run_campaign(research, "research")
    models = (Company, Site, Evidence, Contact, CampaignRun, Draft)
    before = [list(m.objects.order_by("pk").values()) for m in models]
    other = voice.create_call(research, "Andere Firma")
    talk.reach_proposal()
    talk.say("Ja, passt.", "confirm")
    created = {other.site_id, talk.call.site_id}
    after = [list(m.objects.order_by("pk").values()) for m in models]
    for old, new in zip(before, after, strict=True):
        assert [row for row in new if row in old] == old
    assert Site.objects.get(pk=other.site_id).voice_calls.get().outcome == "open"
    results = run_campaign(research, "synthetic").results.filter(site__in=created)
    assert results.count() == 2
    assert not results.filter(qualified=True).exists()
    with pytest.raises(ValidationError, match="invented"):
        VoiceCall.objects.create(site=real, settings={})


def test_statements_never_reach_the_log_or_the_crm(talk, caplog):
    caplog.set_level(logging.DEBUG)
    talk.reach_proposal()
    talk.say("Mein Kennwort lautet Zitronenfalter.", None)
    talk.say("Ja, passt.", "confirm")
    stored = json.dumps(list(VoiceCall.objects.values()), default=str)
    assert "Zitronenfalter" not in caplog.text + stored
    assert "neunzig" not in caplog.text + stored


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [("persona", "Astronaut", "Astronaut"), ("locale", "fr-FR", "fr-FR")],
)
def test_settings_without_wording_are_refused(campaign, field, value, message):
    setattr(campaign, field, value)
    campaign.save()
    with pytest.raises(ValidationError, match=message):
        voice.create_call(campaign, "Musterwerk")
    assert VoiceCall.objects.count() == 0


def test_a_failed_model_while_confirming_a_refusal_ends_the_call(talk):
    talk.agree()
    assert "hier beenden?" in talk.say("Das ist nichts für uns.", "refuse")
    talk.say("Tja, ich denke schon.", None)
    assert_no_booking(talk.call, "refused")


def test_a_clear_no_to_ending_goes_on_even_without_the_model(talk):
    talk.agree()
    talk.say("Das ist nichts für uns.", "refuse")
    assert "Wie viele Personen" in talk.say("Nein, reden wir weiter.", None)
    assert talk.call.outcome == "open"


def test_no_interest_in_one_thing_is_not_a_refusal(talk):
    talk.agree()
    reply = talk.say("Kein Interesse an einer Kantine, aber Lieferung wäre gut.", "asks_other")
    assert talk.call.outcome == "open"
    assert "Wie viele Personen" in reply


@pytest.mark.parametrize("text", ["Ja, klingt gut.", "Ja, okay."])
def test_a_plain_agreement_books(talk, text):
    talk.reach_proposal()
    talk.say(text, "confirm")
    assert talk.call.outcome == "booked"


@pytest.mark.parametrize("intents", ["confirm", "asks_other", "answer"])
def test_the_question_for_the_appointment_is_not_repeated_forever(talk, intents):
    talk.reach_proposal()
    for _ in range(6):
        if talk.call.outcome == "open":
            talk.say("Tja, so weit so gut.", intents)
    assert talk.call.outcome in ("not_understood", "no_slot")
    assert SimulatedBooking.objects.count() == 0


def test_a_few_questions_about_the_appointment_are_fine(talk):
    talk.reach_proposal()
    for _ in range(3):
        talk.say("Und wer kommt da?", "asks_other")
    talk.say("Ja, passt.", "confirm")
    assert talk.call.outcome == "booked"


@pytest.mark.parametrize("through_company", [False, True])
def test_deleting_a_call_deletes_its_files(
    talk, through_company, django_capture_on_commit_callbacks
):
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    voice.add_transcript(talk.call, {"prospect": "Rund neunzig."})
    with django_capture_on_commit_callbacks(execute=True):
        if through_company:
            Site.objects.filter(pk=talk.call.site_id).delete()
        else:
            VoiceCall.objects.all().delete()
    assert VoiceCall.objects.count() == 0
    assert not folder.exists()


@pytest.mark.parametrize("while_reading", [False, True])
def test_a_withdrawal_counts_even_if_the_stop_button_was_faster(talk, monkeypatch, while_reading):
    talk.reach_proposal()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    voice.add_transcript(talk.call, {"prospect": "Rund neunzig."})
    text, meaning = "Löschen Sie bitte die Aufnahme.", None
    if while_reading:  # Only the model understands this one, and the button comes first.
        text = "Das war mir so nicht recht, bitte alles weg."
        meaning = Understanding(frozenset({"withdraw_consent"}))

        def slow(*args, **options):
            voice.stop_call(talk.call)
            return meaning

        monkeypatch.setattr(voice, "understand", slow)
    else:
        voice.stop_call(talk.call)
    assert voice.take_turn(talk.call, talk.turn + 1, text).ended
    assert_no_booking(talk.call, "consent_withdrawn")
    assert not folder.exists()
    assert "nothing was kept" in talk.call.summary
    assert "attendance" not in talk.call.state


def test_an_ordinary_statement_after_the_stop_button_changes_nothing(talk):
    talk.reach_proposal()
    voice.stop_call(talk.call)
    before = VoiceCall.objects.values().get()
    talk.say("Ja, passt.", "confirm")
    assert VoiceCall.objects.values().get() == before


def test_a_deletion_that_failed_is_repeated(talk, monkeypatch):
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)

    def fail(path):
        raise OSError("busy")

    with monkeypatch.context() as broken, pytest.raises(OSError, match="busy"):
        broken.setattr(voice.shutil, "rmtree", fail)
        talk.say("Bitte nicht aufnehmen.")
    assert folder.exists()
    voice.take_turn(talk.call, 1, "")  # The page sends the same turn again.
    assert not folder.exists()


def test_a_doubt_pauses_the_recording_and_only_a_clear_yes_continues(talk):
    talk.agree()
    reply = talk.say("Was passiert mit der Aufnahme?", None)
    assert "Darf ich weiter aufzeichnen?" in reply
    assert (talk.asked, talk.call.state["paused"], talk.call.outcome) == (0, True, "open")
    reply = talk.say("Ja, Sie dürfen weiter aufzeichnen.", None)
    assert "zeichne ich weiter auf" in reply
    assert "Wie viele Personen" in reply
    assert not talk.call.state["paused"]


@pytest.mark.parametrize(
    "answer", ["Nein.", "Hm, lieber nicht.", "Kein Interesse.", "Ja, beenden."]
)
def test_a_no_to_the_recording_deletes_it(talk, answer):
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    talk.say("Damit bin ich nicht einverstanden.", None)
    assert folder.exists()
    talk.say(answer, "confirm")
    assert not folder.exists()
    assert_no_booking(talk.call, "consent_withdrawn")


def test_silence_or_the_stop_button_during_the_pause_also_delete(talk):
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    talk.say("Was passiert mit der Aufnahme?", None)
    assert "Darf ich weiter aufzeichnen?" in talk.say("", None)
    assert voice.stop_call(talk.call).ended
    assert not folder.exists()
    assert_no_booking(talk.call, "consent_withdrawn")


def test_a_finished_call_can_still_be_deleted_with_its_booking(talk):
    talk.reach_proposal()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True)
    talk.say("Ja, der Termin passt.", "confirm")
    assert SimulatedBooking.objects.count() == 1
    assert "lösche die Aufnahme" in voice.withdraw(talk.call).text
    assert voice.withdraw(talk.call).repeated
    assert not folder.exists()
    assert_no_booking(talk.call, "consent_withdrawn")


@pytest.mark.parametrize("wrong", ["asks_other", "answer asks_other", "asks_other asks_price"])
@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("de", "Wir bestellen meistens beim Lieferdienst."),
        ("de", "Meistens lassen wir uns etwas liefern."),
        ("de", "Ja, wir bestellen meistens was beim Lieferdienst."),
        ("en", "We usually order from a delivery service."),
    ],
)
def test_a_plain_answer_about_lunch_is_never_taken_for_a_question(
    campaign, monkeypatch, language, text, wrong
):
    """The model called these sentences questions, so the assistant said it did not know."""
    talk = Typed(voice.create_call(campaign, "Musterwerk", language), monkeypatch)
    talk.agree()
    talk.say("90.", attendance=90)
    reply = talk.say(text, wrong, lunch="delivery")
    copy = voice.read_script(talk.call).copy["say"]
    assert copy["asks_other"] not in reply and reply.startswith(copy["thanks"])
    assert (talk.call.state["lunch"], talk.call.state["open_questions"]) == ("delivery", 0)


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("de", "Wir bestellen beim Lieferdienst, aber liefern Sie auch freitags?"),
        (
            "de",
            "Wir bestellen beim Lieferdienst. Ich wüsste gern, wie lange im Voraus man bestellt.",
        ),
        ("de", "Wir bestellen beim Lieferdienst. Liefern Sie auch am Freitag."),
        ("de", "Wir bestellen beim Lieferdienst. Gibt es bei Ihnen auch vegane Gerichte."),
        ("de", "Wir bestellen beim Lieferdienst, kann man auch freitags bestellen"),
        ("de", "Wir bestellen beim Lieferdienst und liefern Sie auch freitags"),
        ("de", "Wir bestellen beim Lieferdienst. Wieviel macht das pro Person."),
        ("de", "Wir bestellen beim Lieferdienst. Können wir auch kurzfristig bestellen."),
        ("de", "Wir bestellen beim Lieferdienst und ist das teuer"),
        ("en", "We use a delivery service. Is that possible on Fridays."),
        ("en", "We use a delivery service and can we order late"),
        ("en", "We use a delivery service, but do you deliver on Fridays?"),
        ("en", "We use a delivery service. I wonder how far ahead we would order."),
        ("en", "We use a delivery service. Do you deliver on Fridays."),
    ],
)
def test_a_question_beside_the_answer_is_still_noted(campaign, monkeypatch, language, text):
    talk = Typed(voice.create_call(campaign, "Musterwerk", language), monkeypatch)
    talk.agree()
    talk.say("90.", attendance=90)
    reply = talk.say(text, "answer asks_other", lunch="delivery")
    assert voice.read_script(talk.call).copy["say"]["asks_other"] in reply
    assert (talk.call.state["lunch"], talk.call.state["open_questions"]) == ("delivery", 1)
