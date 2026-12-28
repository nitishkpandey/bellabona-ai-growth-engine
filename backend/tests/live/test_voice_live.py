"""Real speech and the real local model. Run with: pytest -m live_ai tests/live

A macOS voice plays the prospect, so this shows that the technology works, not how a person
would find it. Run prepare_voice first, as before a demo. Results and one recording are kept in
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

from core.llm.local_model import ModelProblem
from engines.outreach_engine import voice
from outreach import speech, voice_audio
from outreach.models import SimulatedBooking
from outreach.understanding import understand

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


@pytest.fixture(autouse=True)
def offline():
    """Replaces the network block of the default tests. The model address is checked in code."""


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def spoken(tmp_path):
    """A German sentence as the call page would send it."""

    def speak(text):
        path = tmp_path / "prospect.wav"
        command = ["/usr/bin/say", "-v", "Anna", "-o", str(path), "--data-format=LEI16@48000"]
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
        sound = self.spoken(text)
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


def test_silence_is_not_turned_into_words(tmp_path):
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 48_000, 0, "NONE", "not compressed"))
        file.writeframes(b"\x01\x00" * 96_000)
    assert speech.hear(path) == ""


def test_unseen_statements_are_understood(config):
    rows = []
    for question, statement, expected in UNSEEN:
        started, found = time.monotonic(), []
        try:
            found = sorted(understand(question, statement, config["ai"]).intents)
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
        "unseen_statements.json",
        {
            "right": right,
            "total": len(rows),
            "false_refusals": sum(row["false_refusal"] for row in rows),
            "median_seconds": statistics.median(row["seconds"] for row in rows),
            "rows": rows,
        },
    )
    assert right >= 0.8 * len(rows)
