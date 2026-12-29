"""Real speech and the real local model. Run with: pytest -m live_ai tests/live

A macOS voice plays the prospect, so this shows that the technology works, not how a person
would find it. Run prepare_voice first. Results and one recording are kept in
var/voice_evidence/ or in the folder named by VOICE_EVIDENCE.
"""

import json
import os
import statistics
import subprocess
import time
import wave
from pathlib import Path

import pytest
from django.conf import settings as project
from django.utils import timezone

from core.llm.local_model import ModelProblem
from engines.outreach_engine import voice
from engines.outreach_engine.understanding import understand
from integrations.voice import speech
from outreach import voice_audio
from outreach.models import SimulatedBooking

pytestmark = pytest.mark.live_ai
EVIDENCE = Path(os.environ.get("VOICE_EVIDENCE", project.VAR_DIR / "voice_evidence"))

ATTENDANCE = "Wie viele Personen sind an einem normalen Tag bei Ihnen vor Ort?"
LUNCH = "Wie ist das Mittagessen heute bei Ihnen geregelt?"
ROLE = "Sind Sie bei Ihnen für die Organisation des Mittagessens zuständig?"
SLOT = "Mein Vorschlag ist Montag, der 8. März 2027, um 10 Uhr. Passt Ihnen genau dieser Termin?"
# Written after the prompt was fixed. None of these sentences was used to improve it.
UNSEEN = [
    (
        LUNCH,
        "Im Haus wird jeden Tag frisch gekocht, wir haben eine eigene Betriebsküche.",
        "has_canteen",
    ),
    (SLOT, "Ehrlich gesagt sind wir mit unserem Betriebsrestaurant gut versorgt.", "has_canteen"),
    (
        ATTENDANCE,
        "Bei uns gibt es doch längst ein Casino für die Belegschaft.",
        "has_canteen",
    ),
    (LUNCH, "So viel Geld können wir dafür nicht in die Hand nehmen.", "too_expensive"),
    (SLOT, "Das sprengt leider unser Budget.", "too_expensive"),
    (LUNCH, "Zehn Euro pro Essen, das zahlt hier keiner.", "too_expensive"),
    (LUNCH, "Wir haben eine Kantine, und günstiger ist die auch.", "has_canteen too_expensive"),
    (
        ATTENDANCE,
        "Unter der Woche sitzen hier an die hundertzehn Leute.",
        "answer",
    ),
    (LUNCH, "Jeder bringt sich seine Brotdose mit.", "answer"),
    (ROLE, "Da habe ich den Hut auf.", "answer"),
    (ROLE, "Darum kümmert sich bei uns die Personalabteilung, nicht ich.", "wrong_contact"),
    (
        ATTENDANCE,
        "Hier ist die Werkstatt, ich habe damit nichts zu tun.",
        "wrong_contact",
    ),
    (SLOT, "Jawohl, so machen wir das.", "confirm"),
    (SLOT, "Da bin ich leider im Urlaub.", "decline_slot"),
    (SLOT, "Können wir das auf den Nachmittag legen?", "decline_slot"),
    (LUNCH, "Mit wem spreche ich da eigentlich?", "asks_identity"),
    (LUNCH, "Wie lange im Voraus müsste man bestellen?", "asks_other"),
    (ATTENDANCE, "Welche Preise haben Sie denn?", "asks_price"),
    (ATTENDANCE, "Hören Sie, das Thema ist für uns erledigt, auf Wiederhören.", "refuse"),
    (LUNCH, "Der Dings hat gestern den blauen gemacht.", "unclear"),
]


PEOPLE = "How many people are on site on a normal day?"
FOOD = "How is lunch organised at your office today?"
JOB = "Are you the person who organises lunch at your office?"
TIME = "My suggestion is Monday, 8 March 2027, at 10 a.m. Does exactly this time suit you?"
# The same kinds of statements, also written after the prompt and never used to improve it.
UNSEEN_ENGLISH = [
    (FOOD, "We cook fresh every day, there is a kitchen team in the house.", "has_canteen"),
    (TIME, "To be honest, our staff restaurant looks after us well.", "has_canteen"),
    (FOOD, "We can't put that kind of money into it.", "too_expensive"),
    (TIME, "That is way over our budget.", "too_expensive"),
    (FOOD, "We have a canteen, and it is cheaper too.", "has_canteen too_expensive"),
    (PEOPLE, "During the week there are close to a hundred and ten of us here.", "answer"),
    (FOOD, "Everybody brings their own lunch box.", "answer"),
    (FOOD, "A caterer drops something off every day.", "answer"),
    (JOB, "That lands on my desk, yes.", "answer"),
    (JOB, "Human resources looks after that, not me.", "wrong_contact"),
    (TIME, "Yes, let's do it like that.", "confirm"),
    (TIME, "I'm on holiday then, unfortunately.", "decline_slot"),
    (TIME, "Can we move that to the afternoon?", "decline_slot"),
    (FOOD, "Who am I speaking to, actually?", "asks_identity"),
    (FOOD, "How far in advance would we have to order?", "asks_other"),
    (PEOPLE, "What are your prices?", "asks_price"),
    (PEOPLE, "Look, this topic is settled for us, goodbye.", "refuse"),
    (FOOD, "The thing did the blue one yesterday.", "unclear"),
]


@pytest.fixture(autouse=True)
def offline():
    """Replaces the network block of the default tests. The model address is checked in code."""


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def spoken(tmp_path):
    """A sentence as the call page would send it. The prospect's voice is not the assistant's."""

    def speak(text, language="de"):
        path = tmp_path / "prospect.wav"
        person = {"de": "Anna", "en": "Daniel"}[language]
        command = ["/usr/bin/say", "-v", person, "-o", str(path), "--data-format=LEI16@48000"]
        subprocess.run([*command, text], check=True)  # noqa: S603
        with wave.open(str(path)) as file:
            assert file.getnframes() > 4800
        return path.read_bytes()

    return speak


def keep(name, content):
    EVIDENCE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = EVIDENCE / name
    path.write_bytes(
        content
        if isinstance(content, bytes)
        else json.dumps(content, ensure_ascii=False, indent=1).encode()
    )
    path.chmod(0o600)


class Phone:
    def __init__(self, call, spoken):
        self.call, self.spoken, self.number, self.log = call, spoken, 0, []

    def start(self):
        return voice_audio.start(self.call, True).reply.text

    def say(self, text):
        self.number += 1
        sound = self.spoken(text, voice.language_of(self.call))
        started = time.monotonic()
        result = voice_audio.turn(self.call, self.number, sound)
        total = round(time.monotonic() - started, 2)
        self.call.refresh_from_db()
        assert result.sound
        self.log.append(
            {
                "said": text,
                "heard": result.heard,
                "reply": result.reply.text,
                "seconds": {**result.seconds, "until_reply": total},
            }
        )
        return result.reply.text


def test_a_spoken_call_with_both_objections_ends_in_one_simulated_booking(campaign, spoken):
    phone = Phone(voice.create_call(campaign, "Musterwerk"), spoken)
    text, sound = voice_audio.disclosure(phone.call)
    assert "KI-Assistent" in text
    assert sound
    assert not voice.recording_folder(phone.call).exists()
    phone.start()
    try:
        phone.say("Bei uns sind es an den meisten Tagen ungefähr fünfundachtzig Leute.")
        assert "Kantine" in phone.say("Da haben wir schon eine kleine Kantine im Haus.")
        phone.say("Entschuldigung, ich meinte fünfundneunzig Leute, nicht fünfundachtzig.")
        assert "7 Euro 90" in phone.say("Ich fürchte, das wird uns einfach zu teuer.")
        assert "genau dieser Termin" in phone.say("Ja, das liegt bei mir.")
        assert "11 Uhr" in phone.say("Ginge es auch um elf Uhr?")
        assert SimulatedBooking.objects.count() == 0
        phone.say("Ja, dieser Termin passt mir.")
        assert SimulatedBooking.objects.count() == 1
        assert phone.call.outcome == "booked"
        assert phone.call.state["attendance"] == 95
        assert sorted(phone.call.state["objections"]) == ["canteen", "price"]
        recording = voice.recording_folder(phone.call) / "call.wav"
        with wave.open(str(recording)) as file:
            assert file.getnframes() / file.getframerate() > 60
        keep("synthetic_call.wav", recording.read_bytes())
        keep(
            "synthetic_call_crm.json",
            {
                "outcome": phone.call.outcome,
                "next_action": phone.call.next_action,
                "summary": phone.call.summary,
            },
        )
    finally:
        keep("synthetic_call_turns.json", phone.log)


def test_a_spoken_english_call_keeps_earlier_answers_until_the_booking(campaign, spoken):
    phone = Phone(voice.create_call(campaign, "Musterwerk", "en"), spoken)
    text, sound = voice_audio.disclosure(phone.call)
    assert "AI assistant" in text and sound
    assert not voice.recording_folder(phone.call).exists()
    phone.start()
    try:
        phone.say("We have ninety employees.")
        assert phone.call.state["attendance"] == 90
        assert "still here" in phone.say("Please don't hang up.")
        assert "Are you the person" in phone.say("We already use a delivery service.")
        assert phone.call.state["lunch"] == "delivery"
        assert "7 euros 90" in phone.say("I am afraid that is simply too expensive for us.")
        assert "exactly this time" in phone.say("Yes, I am responsible for that.")
        assert "11 a.m." in phone.say("Would eleven o'clock work as well?")
        assert SimulatedBooking.objects.count() == 0
        phone.say("Yes, that time works for me.")
        assert SimulatedBooking.objects.count() == 1
        assert phone.call.outcome == "booked"
        for part in ("about 90", "Lunch today: delivery", "Objections: price", "11 a.m."):
            assert part in phone.call.summary
        heard = " ".join(entry["heard"] for entry in phone.log).lower()
        for word in ("employees", "hang up", "delivery", "expensive", "responsible", "works"):
            assert word in heard
        recording = voice.recording_folder(phone.call) / "call.wav"
        with wave.open(str(recording)) as file:
            assert file.getnframes() / file.getframerate() > 45
        keep("synthetic_call_en.wav", recording.read_bytes())
        keep("synthetic_call_en_crm.json", {"summary": phone.call.summary})
    finally:
        keep("synthetic_call_en_turns.json", phone.log)


@pytest.mark.parametrize(
    ("language", "lines", "part"),
    [
        (
            "en",
            ("We already have a canteen in the building.", "Please turn the microphone off."),
            "canteen",
        ),
        (
            "de",
            ("Wir haben schon eine Kantine im Haus.", "Bitte machen Sie das Mikrofon aus."),
            "Kantine",
        ),
    ],
)
def test_the_spoken_microphone_off_deletes_the_recording(campaign, spoken, language, lines, part):
    phone = Phone(voice.create_call(campaign, "Musterwerk", language), spoken)
    phone.start()
    try:
        assert part in phone.say(lines[0])
        assert voice.recording_folder(phone.call).exists()
        phone.say(lines[1])
    finally:
        keep(f"synthetic_microphone_off_{language}.json", phone.log)
    assert phone.call.outcome == "consent_withdrawn"
    assert not voice.recording_folder(phone.call).exists()


def test_a_spoken_refusal_ends_at_once(campaign, spoken):
    phone = Phone(voice.create_call(campaign, "Musterwerk"), spoken)
    phone.start()
    try:
        assert "melden uns nicht mehr" in phone.say(
            "Vielen Dank, aber wir haben kein Interesse. Rufen Sie bitte nicht mehr an."
        )
    finally:
        keep("synthetic_refusal_turns.json", phone.log)
    assert (phone.call.outcome, phone.call.next_action) == ("refused", "none")
    assert SimulatedBooking.objects.count() == 0


# Written after the rules were changed and never used to improve them.
INTERRUPTED = [
    (
        "de",
        "Wird das hier gerade aufgezeichnet?",
        "Ja, Augenblick, ich mache nur schnell die Tür zu.",
        ("Ja, damit bin ich einverstanden.", "Nein, das möchte ich nicht."),
        "Unser Büro haben wir 2017 bezogen.",
    ),
    (
        "en",
        "Is this being recorded?",
        "Yes, one moment, somebody is at the door.",
        ("Yes, please go on recording.", "No, I do not want that."),
        "We moved into this office in the summer of 2017.",
    ),
]


@pytest.mark.parametrize("language, doubt, wait, answers, moved", INTERRUPTED)
@pytest.mark.parametrize("agrees", [True, False])
def test_a_spoken_interruption_is_asked_again_before_recording_goes_on(
    campaign, spoken, language, doubt, wait, answers, moved, agrees
):
    phone = Phone(voice.create_call(campaign, "Musterwerk", language), spoken)
    phone.start()
    try:
        question = phone.say(doubt)
        assert phone.call.state["paused"]
        assert phone.say(wait).endswith(question)
        assert phone.call.state["paused"] and phone.call.outcome == "open"
        phone.say(answers[0] if agrees else answers[1])
        if agrees:
            assert not phone.call.state["paused"] and phone.call.outcome == "open"
            phone.say(moved)
            assert phone.call.state["attendance"] is None
        else:
            assert phone.call.outcome == "consent_withdrawn"
        assert voice.recording_folder(phone.call).exists() == agrees
    finally:
        keep(f"synthetic_interruption_{language}_{agrees}.json", phone.log)


@pytest.mark.parametrize(
    "language, limit, yes",
    [
        ("de", "Ja, bis zehn Uhr habe ich Zeit.", "Ja, genau dieser Termin passt mir."),
        ("en", "Yes, I am free until ten o'clock.", "Yes, exactly that time works for me."),
    ],
)
def test_a_spoken_limit_books_nothing_until_the_exact_yes(campaign, spoken, language, limit, yes):
    call = voice.create_call(campaign, "Musterwerk", language)
    phone = Phone(call, spoken)
    phone.start()
    call.refresh_from_db()
    call.state.update(attendance=90, lunch="delivery", decides="yes", stage="slot", proposals=1)
    now = timezone.localtime()
    slot = voice.read_script(call).calendar.next_slot(now)
    call.state["slot"] = slot.isoformat()
    call.save()
    try:
        phone.say(limit)
        assert SimulatedBooking.objects.count() == 0 and phone.call.outcome == "open"
        assert phone.call.state["slot"] == slot.isoformat()
        phone.say(yes)
        assert SimulatedBooking.objects.count() == 1
    finally:
        keep(f"synthetic_limit_{language}.json", phone.log)


def test_silence_is_not_turned_into_words(tmp_path):
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 48_000, 0, "NONE", "not compressed"))
        file.writeframes(b"\x01\x00" * 96_000)
    assert speech.hear(path) == ""


@pytest.mark.parametrize(("language", "cases"), [("de", UNSEEN), ("en", UNSEEN_ENGLISH)])
def test_unseen_statements_are_understood(config, language, cases):
    rows = []
    for question, statement, expected in cases:
        started, found = time.monotonic(), []
        try:
            found = sorted(understand(question, statement, config["ai"], language=language).intents)
        except ModelProblem as problem:
            found = [f"problem: {problem}"]
        rows.append(
            {
                "statement": statement,
                "expected": expected,
                "found": found,
                "right": set(expected.split()) <= set(found),
                "false_refusal": "refuse" in found and expected != "refuse",
                "seconds": round(time.monotonic() - started, 2),
            }
        )
    right = sum(row["right"] for row in rows)
    keep(
        f"unseen_statements_{language}.json",
        {
            "right": right,
            "total": len(rows),
            "false_refusals": sum(row["false_refusal"] for row in rows),
            "median_seconds": statistics.median(row["seconds"] for row in rows),
            "rows": rows,
        },
    )
    assert right >= 0.8 * len(rows)
