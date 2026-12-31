"""The call page: who may use it, what happens before consent, and what is stored."""

import io
import json
import sys
import wave
from pathlib import Path

import pytest
from django.conf import settings as project
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, User
from django.core.management import CommandError
from django.urls import reverse

from core.llm import local_model
from engines.outreach_engine import understanding, voice
from engines.outreach_engine.understanding import Understanding
from integrations.voice import speech
from outreach.models import SimulatedBooking, VoiceCall


def recording(seconds=1, rate=16_000, channels=1):
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        file.writeframes(b"\x00\x10" * channels * int(rate * seconds))
    return out.getvalue()


@pytest.fixture(autouse=True)
def speech_tools(settings, tmp_path, monkeypatch):
    """Stands in for the speech worker. Tests set what is heard."""
    settings.VAR_DIR = tmp_path
    tools = {"heard": "Rund neunzig.", "requests": []}

    def ask(**request):
        tools["requests"].append(request)
        if request["do"] == "hear":
            if tools["heard"] is None:
                raise speech.SpeechProblem("The speech tools did not answer.")
            return {"text": tools["heard"]}
        Path(request["path"]).write_bytes(recording(0.1))
        return {}

    monkeypatch.setattr(speech.worker, "ask", ask)
    meaning = Understanding(frozenset({"answer"}), attendance=90)
    monkeypatch.setattr(voice, "understand", lambda *args, **options: meaning)
    return tools


@pytest.fixture
def call(campaign):
    return voice.create_call(campaign, "Musterwerk")


def url(call, name, **values):
    return reverse(f"admin:outreach_voicecall_{name}", kwargs={"pk": call.pk, **values})


def send(client, call, number, data=None):
    return client.post(
        url(call, "turn", number=number), data or recording(), content_type="audio/wav"
    )


def files(call):
    return sorted(p.name for p in voice.recording_folder(call).glob("*"))


def test_only_staff_with_permission_reach_the_call(client, call):
    routes = [("talk", {}), ("disclosure", {}), ("consent", {}), ("turn", {"number": 1})]
    paths = [url(call, name, **values) for name, values in [*routes, ("stop", {})]]
    assert all("/admin/login/" in client.post(path)["Location"] for path in paths)
    viewer = get_user_model().objects.create_user("viewer", is_staff=True)
    viewer.user_permissions.set(Permission.objects.filter(codename="view_voicecall"))
    client.force_login(viewer)
    assert client.get(paths[0]).status_code == 403
    assert [client.post(path).status_code for path in paths[1:]] == [403] * 4
    call.refresh_from_db()
    assert (call.outcome, call.consent_at) == ("open", None)


def test_nothing_is_heard_or_stored_before_consent(admin_client, call, speech_tools, tmp_path):
    page = admin_client.get(url(call, "talk")).content.decode()
    assert "Das Mikrofon ist aus." in page
    assert "Ja, ich stimme der Aufzeichnung zu" in page
    first = admin_client.post(url(call, "disclosure")).json()
    assert "KI-Assistent, kein Mensch" in first["text"]
    assert first["sound"]
    assert send(admin_client, call, 1).status_code == 403
    assert admin_client.post(url(call, "consent"), {"agreed": "maybe"}).status_code == 400
    assert {r["do"] for r in speech_tools["requests"]} == {"say"}
    assert admin_client.post(url(call, "consent"), {"agreed": "no"}).json()["ended"]
    assert send(admin_client, call, 1).status_code == 403
    assert not (tmp_path / "voice").exists()


def test_the_microphone_is_requested_only_after_consent():
    script = (project.BASE_DIR / "outreach/static/outreach/voice_call.js").read_text()
    assert script.count("getUserMedia") == 1
    handler = script.index('byId("agree").onclick')
    assert handler < script.index('agreed: "yes"') < script.index("getUserMedia")


def test_a_call_over_the_page_keeps_one_private_recording(admin_client, call, speech_tools):
    assert not admin_client.post(url(call, "consent"), {"agreed": "yes"}).json()["ended"]
    data = send(admin_client, call, 1).json()
    assert (data["heard"], data["turn"], data["ended"]) == ("Rund neunzig.", 1, False)
    assert set(data["seconds"]) == {"listen", "understand", "speak"}
    assert files(call) == [
        *("transcript.jsonl", "turn-000-b.wav", "turn-001-a.wav", "turn-001-b.wav")
    ]
    speech_tools["heard"] = "Nein danke."
    assert send(admin_client, call, 2).json()["ended"]
    assert files(call) == ["call.wav", "transcript.jsonl"]
    folder = voice.recording_folder(call)
    assert folder.stat().st_mode & 0o777 == 0o700
    assert {p.stat().st_mode & 0o777 for p in folder.iterdir()} == {0o600}
    joined = speech_tools["requests"][-1]["paths"]
    assert [Path(p).name for p in joined] == [
        *("turn-000-b.wav", "turn-001-a.wav", "turn-001-b.wav"),
        *("turn-002-a.wav", "turn-002-b.wav"),
    ]
    lines = (folder / "transcript.jsonl").read_text().splitlines()
    assert json.loads(lines[1])["prospect"] == "Rund neunzig."
    call.refresh_from_db()
    assert (call.outcome, SimulatedBooking.objects.count()) == ("refused", 0)


def test_the_same_request_twice_is_answered_once(admin_client, call, speech_tools):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    first = send(admin_client, call, 1).json()
    saved = VoiceCall.objects.values().get()
    again = send(admin_client, call, 1).json()
    assert (again["text"], again["turn"]) == (first["text"], 1)
    assert VoiceCall.objects.values().get() == saved
    assert sum(r["do"] == "hear" for r in speech_tools["requests"]) == 1
    assert send(admin_client, call, 7).status_code == 409


def test_a_skipped_turn_never_reaches_the_recording(admin_client, call, speech_tools):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    send(admin_client, call, 1)
    saved, before = VoiceCall.objects.values().get(), files(call)
    for number in (3, 99):
        assert send(admin_client, call, number).status_code == 409
    assert files(call) == before
    assert VoiceCall.objects.values().get() == saved
    assert sum(r["do"] == "hear" for r in speech_tools["requests"]) == 1
    assert send(admin_client, call, 1).json()["turn"] == 1  # A completed turn is safe to repeat.
    speech_tools["heard"] = "Nein danke."
    assert send(admin_client, call, 2).json()["ended"]
    joined = [Path(p).name for p in speech_tools["requests"][-1]["paths"]]
    assert [name for name in joined if name.endswith("-a.wav")] == [
        "turn-001-a.wav",
        "turn-002-a.wav",
    ]
    assert send(admin_client, call, 9).json()["ended"]
    assert files(call) == ["call.wav", "transcript.jsonl"]


def test_failed_speech_tools_change_nothing_and_can_be_retried(admin_client, call, speech_tools):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    speech_tools["heard"] = None
    assert send(admin_client, call, 1).status_code == 503
    speech_tools["heard"] = "Rund neunzig."
    assert send(admin_client, call, 1).json()["turn"] == 1


@pytest.mark.parametrize(
    "data",
    [
        b"no sound",
        b"RIFF",
        recording(channels=2),
        recording(rate=4_000),
        recording(seconds=28),
    ],
)
def test_other_files_are_refused(admin_client, call, speech_tools, data):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    assert send(admin_client, call, 1, data).status_code == 503
    assert "hear" not in {r["do"] for r in speech_tools["requests"]}


def test_withdrawn_consent_leaves_no_file(admin_client, call, speech_tools):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    send(admin_client, call, 1)
    speech_tools["heard"] = "Stopp, keine Aufnahme mehr."
    assert send(admin_client, call, 2).json()["ended"]
    assert not voice.recording_folder(call).exists()


def test_the_stop_button_and_the_crm_page(admin_client, call):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    assert admin_client.post(url(call, "stop")).json()["ended"]
    assert admin_client.post(url(call, "stop")).json()["ended"]
    change = reverse("admin:outreach_voicecall_change", args=[call.pk])
    page = admin_client.get(change).content.decode()
    assert "SIMULATION with an invented prospect" in page
    assert "Stopped by the user" in page
    assert "schon geführt" in admin_client.get(url(call, "talk")).content.decode()
    admin_client.post(change, {"outcome": "booked", "next_action": "review"})
    call.refresh_from_db()
    assert (call.outcome, call.next_action) == ("stopped", "none")


def test_the_start_command_makes_a_labelled_invented_record(campaign, run_command):
    text = run_command("create_voice_call", company="Musterbau")
    call = VoiceCall.objects.get()
    assert call.site.company.name == "Musterbau"
    assert call.site.data_class == "synthetic"
    assert url(call, "talk") in text


def test_a_reply_without_sound_still_reaches_the_page(admin_client, call, monkeypatch):
    def fail(**request):
        raise speech.SpeechProblem("The speech tools did not answer.")

    monkeypatch.setattr(speech.worker, "ask", fail)
    assert admin_client.post(url(call, "disclosure")).json()["sound"] is None
    data = admin_client.post(url(call, "consent"), {"agreed": "yes"}).json()
    assert data["sound"] is None
    assert "Wie viele Personen" in data["text"]
    assert admin_client.post(url(call, "stop")).json()["ended"]


@pytest.fixture
def small_worker(settings, tmp_path, monkeypatch):
    """A real process with the same line protocol but without speech models."""
    script = tmp_path / "worker.py"
    script.write_text(
        "import json, sys, time\n"
        "print(json.dumps({'ready': True}), flush=True)\n"
        "for line in sys.stdin:\n"
        "    text = json.loads(line)['text']\n"
        "    if text == 'crash': sys.exit(1)\n"
        "    if text == 'hang': time.sleep(60)\n"
        "    print(json.dumps({'error': 'X'} if text == 'bad' else {'text': text}), flush=True)\n"
    )
    monkeypatch.setattr(speech, "WORKER", script)
    tools = dict.fromkeys(("python", "listen_model", "speak_model"), sys.executable)
    settings.VOICE = {**settings.VOICE, **tools, "speech_timeout_s": 2}
    worker = speech.SpeechWorker()
    yield worker
    worker.close()


@pytest.mark.parametrize("trouble", ["crash", "hang"])
def test_a_broken_speech_process_is_replaced(small_worker, trouble):
    assert small_worker.ask(text="Grüße")["text"] == "Grüße"
    with pytest.raises(speech.SpeechProblem, match="did not answer"):
        small_worker.ask(text=trouble)
    # A late answer to the old request must never be taken for the next one.
    assert small_worker.ask(text="danach")["text"] == "danach"


def test_one_bad_file_does_not_end_the_speech_process(small_worker):
    with pytest.raises(speech.SpeechProblem, match="reported X"):
        small_worker.ask(text="bad")
    assert small_worker.ask(text="weiter")["text"] == "weiter"


def test_missing_speech_tools_are_named(settings, tmp_path):
    settings.VOICE = {**settings.VOICE, "python": tmp_path / "missing-python"}
    with pytest.raises(speech.SpeechProblem, match="missing-python"):
        speech.SpeechWorker().ask(do="hear", path="x")


@pytest.mark.parametrize(
    "answer",
    [
        "no json",
        "[]",
        "{}",
        '{"intents":[],"attendance":null,"lunch":null,"decides":null}',
        '{"intents":["book_now"],"attendance":null,"lunch":null,"decides":null}',
        '{"intents":["answer"],"attendance":"90","lunch":null,"decides":null}',
        '{"intents":["answer"],"attendance":true,"lunch":null,"decides":null}',
        '{"intents":["answer"],"attendance":null,"lunch":"pizza","decides":null}',
        '{"intents":[["answer"]],"attendance":null,"lunch":null,"decides":null}',
    ],
)
def test_a_malformed_model_answer_is_refused(answer):
    with pytest.raises(local_model.ModelProblem):
        understanding.read_answer(answer)


def test_the_model_request(settings, config, monkeypatch):
    class Answer:
        def __init__(self, status):
            self.status = status

        def json(self):
            content = '{"intents":["answer"],"attendance":90,"lunch":null,"decides":null}'
            return {"message": {"content": content}}

    sent, answers = [], [Answer(503), Answer(200)]

    def request(method, address, **options):
        sent.append((address, options))
        return answers.pop(0)

    monkeypatch.setattr(local_model.urllib3, "request", request)
    monkeypatch.setattr(local_model.time, "sleep", lambda seconds: None)
    found = understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    assert found == Understanding(frozenset({"answer"}), attendance=90)
    address, options = sent[1]
    assert address == "http://127.0.0.1:11567/api/chat"
    assert options["json"]["model"] == config["ai"]["model"]
    assert options["timeout"].total == settings.VOICE["model_timeout_s"]
    answers.append(Answer(404))
    with pytest.raises(local_model.ModelProblem, match="not installed"):
        understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    answers += [Answer(503), Answer(503)]
    with pytest.raises(local_model.ModelProblem, match="503"):
        understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    settings.VOICE = {**settings.VOICE, "model_url": "https://models.example.com"}
    with pytest.raises(local_model.ModelProblem, match="this computer"):
        understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    with pytest.raises(local_model.ModelProblem, match="no local model"):
        understanding.understand("Wie viele?", "Neunzig.", {"runtime": "hosted", "model": "x"})


@pytest.fixture
def model(monkeypatch):
    """Records how the preparation asks the model."""
    asked = []

    def understand(question, statement, ai, timeout_s=None):
        asked.append((ai, timeout_s))
        if model.problem:
            raise local_model.ModelProblem(model.problem)
        return Understanding(frozenset({"answer"}))

    model.problem = None
    monkeypatch.setattr("outreach.management.commands.prepare_voice.understand", understand)
    model.asked = asked
    return model


def test_preparation_loads_the_campaign_model_first(settings, campaign, run_command, model):
    text = run_command("prepare_voice")
    # Loading gets its own limit. Then one request must meet the limit of a normal turn.
    limit = settings.VOICE["model_load_timeout_s"]
    ai = campaign.as_settings()["ai"]
    assert model.asked == [(ai, limit), (ai, None)]
    assert limit <= 120
    assert settings.VOICE["model_timeout_s"] == 8
    assert "ready" in text
    assert VoiceCall.objects.count() == 0


def test_preparation_fails_clearly(campaign, run_command, model):
    model.problem = "The model x is not installed."
    with pytest.raises(CommandError, match="not installed"):
        run_command("prepare_voice")


def test_a_speech_failure_is_logged_without_the_statement(
    admin_client, call, speech_tools, monkeypatch, caplog
):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    speech_tools["heard"] = None
    assert send(admin_client, call, 1).status_code == 503
    assert f"Call {call.pk}" in caplog.text and "did not answer" in caplog.text
    caplog.clear()

    def fail(**request):
        raise speech.SpeechProblem("The speech tools stopped.")

    monkeypatch.setattr(speech.worker, "ask", fail)
    assert admin_client.post(url(call, "stop")).json()["sound"] is None
    assert "The speech tools stopped." in caplog.text
    assert "beendet" not in caplog.text


def test_an_open_call_can_be_continued_or_ended_after_a_reload(admin_client, call):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    send(admin_client, call, 1)
    page = admin_client.get(url(call, "talk")).content.decode()
    assert "schon geführt" not in page
    assert 'id="resume"' in page and 'id="stop"' in page and 'data-turn="1"' in page
    assert "Wie ist das Mittagessen" in page
    assert "Ja, ich stimme" not in page  # The consent stands and is not asked for again.
    listed = admin_client.get(reverse("admin:outreach_voicecall_changelist")).content.decode()
    assert url(call, "talk") in listed


def test_nothing_said_during_the_pause_is_kept(admin_client, call, speech_tools):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    before = files(call)
    speech_tools["heard"] = "Was passiert mit der Aufnahme?"
    assert "Darf ich weiter" in send(admin_client, call, 1).json()["text"]
    speech_tools["heard"] = "Ja, gerne."
    send(admin_client, call, 2)
    assert files(call) == before
    speech_tools["heard"] = "Rund neunzig."
    send(admin_client, call, 3)
    assert {"turn-003-a.wav", "turn-003-b.wav"} < set(files(call))


def test_stop_and_delete_removes_everything_at_any_time(admin_client, call):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    send(admin_client, call, 1)
    assert admin_client.post(url(call, "stop")).json()["ended"]
    assert files(call) == ["call.wav", "transcript.jsonl"]
    assert "lösche" in admin_client.post(url(call, "stop"), {"delete": "yes"}).json()["text"]
    assert not voice.recording_folder(call).exists()
    call.refresh_from_db()
    assert call.outcome == "consent_withdrawn"


def test_the_closing_words_do_not_replace_the_last_reply(admin_client, call, speech_tools):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    send(admin_client, call, 1)
    admin_client.post(url(call, "stop"))
    joined = [Path(p).name for p in speech_tools["requests"][-1]["paths"]]
    assert joined[-3:] == ["turn-001-a.wav", "turn-001-b.wav", "turn-001-c.wav"]


@pytest.mark.parametrize("said", ["Bitte keine Aufnahme.", "Rund neunzig."])
def test_stop_while_a_statement_is_being_heard(admin_client, call, monkeypatch, said):
    """The statement is still understood, and only a withdrawal changes the ended call."""
    admin_client.post(url(call, "consent"), {"agreed": "yes"})

    def hear(path, language):
        admin_client.post(url(call, "stop"))
        assert path.exists()  # The stop has not taken the file away.
        return said

    monkeypatch.setattr(speech, "hear", hear)
    assert send(admin_client, call, 1).json()["ended"]
    call.refresh_from_db()
    withdrawn = said.startswith("Bitte")
    assert call.outcome == ("consent_withdrawn" if withdrawn else "stopped")
    assert files(call) == ([] if withdrawn else ["call.wav", "transcript.jsonl"])


def test_a_statement_that_arrives_after_the_stop_can_still_withdraw(
    admin_client, call, speech_tools
):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    admin_client.post(url(call, "stop"))
    speech_tools["heard"] = "Bitte löschen Sie die Aufnahme."
    assert "lösche" in send(admin_client, call, 1).json()["text"]
    assert not voice.recording_folder(call).exists()


def test_a_deletion_while_the_reply_is_spoken_leaves_nothing(admin_client, call, monkeypatch):
    admin_client.post(url(call, "consent"), {"agreed": "yes"})
    say = speech.say

    def slow(text, path, language):
        monkeypatch.setattr(speech, "say", say)
        voice.withdraw(call)
        say(text, path, language)

    monkeypatch.setattr(speech, "say", slow)
    assert send(admin_client, call, 1).status_code == 200
    assert not voice.recording_folder(call).exists()


def held(client, call):
    """A call with consent and one statement, ended by the button."""
    client.post(url(call, "consent"), {"agreed": "yes"})
    send(client, call, 1)
    return client.post(url(call, "stop")).json()


def sound_of(call):
    return (voice.recording_folder(call) / "call.wav").read_bytes()


def listed(client, call):
    calls = client.get("/api/v1/voice/").json()["calls"]
    return next(c for c in calls if c["id"] == call.pk)["recording"]


def test_a_finished_call_can_be_heard(admin_client, call):
    path = url(call, "recording")
    assert held(admin_client, call)["recording"] == path == listed(admin_client, call)
    answer = admin_client.get(path)
    assert (answer.status_code, answer["Content-Type"]) == (200, "audio/wav")
    assert b"".join(answer) == sound_of(call)
    assert "no-store" in answer["Cache-Control"]
    assert f'src="{path}"' in admin_client.get(url(call, "talk")).content.decode()


@pytest.mark.parametrize(
    ("asked", "start", "end"),
    [("bytes=0-", 0, None), ("bytes=100-199", 100, 200), ("bytes=100-99999999", 100, None)],
)
def test_the_player_can_jump_to_a_place(admin_client, call, asked, start, end):
    held(admin_client, call)
    whole = sound_of(call)
    answer = admin_client.get(url(call, "recording"), headers={"range": asked})
    assert (answer.status_code, b"".join(answer)) == (206, whole[start:end])
    last = (end or len(whole)) - 1
    assert answer["Content-Range"] == f"bytes {start}-{last}/{len(whole)}"
    assert answer["Content-Length"] == str(last - start + 1)


def test_a_place_after_the_end_is_refused(admin_client, call):
    held(admin_client, call)
    size = len(sound_of(call))
    answer = admin_client.get(url(call, "recording"), headers={"range": f"bytes={size}-"})
    assert (answer.status_code, answer["Content-Range"]) == (416, f"bytes */{size}")


@pytest.mark.parametrize(
    "asked", ["bytes=-5", "bytes=9-3", "bytes=0-1,4-5", "lines=1-2", "bytes=²-"]
)
def test_any_other_range_gets_the_whole_call(admin_client, call, asked):
    held(admin_client, call)
    answer = admin_client.get(url(call, "recording"), headers={"range": asked})
    assert (answer.status_code, b"".join(answer)) == (200, sound_of(call))


def test_a_place_with_far_too_many_digits_is_no_error(admin_client, call):
    held(admin_client, call)
    asked = {"range": f"bytes={'9' * 5000}-"}
    assert admin_client.get(url(call, "recording"), headers=asked).status_code == 200


def test_a_half_written_recording_is_never_offered(admin_client, call, monkeypatch):
    def full_disk(pieces, target):
        target.write_bytes(recording()[:100])
        raise speech.SpeechProblem("No space left.")

    monkeypatch.setattr(speech, "join", full_disk)
    assert held(admin_client, call)["recording"] == ""
    assert admin_client.get(url(call, "recording")).status_code == 404
    assert "turn-001-a.wav" in files(call) and "call.wav" not in files(call)


def test_a_deletion_while_the_recording_is_joined_leaves_nothing(admin_client, call, monkeypatch):
    join = speech.join

    def slow(pieces, target):
        join(pieces, target)
        voice.withdraw(call)

    monkeypatch.setattr(speech, "join", slow)
    assert held(admin_client, call)["recording"] == ""
    assert not voice.recording_folder(call).exists()


def test_a_call_that_is_still_open_cannot_be_heard(admin_client, call):
    assert admin_client.get(url(call, "recording")).status_code == 404
    data = admin_client.post(url(call, "consent"), {"agreed": "yes"}).json()
    assert data["recording"] == ""
    # Even if a file lay there already.
    (voice.recording_folder(call) / "call.wav").write_bytes(recording())
    assert admin_client.get(url(call, "recording")).status_code == 404
    assert listed(admin_client, call) is None


def test_without_consent_there_is_nothing_to_hear(admin_client, call):
    assert admin_client.post(url(call, "consent"), {"agreed": "no"}).json()["recording"] == ""
    assert admin_client.get(url(call, "recording")).status_code == 404
    assert listed(admin_client, call) is None
    page = admin_client.get(url(call, "talk")).content.decode()
    assert '<div id="recording" hidden>' in page and url(call, "recording") not in page


def test_a_deleted_recording_cannot_be_heard(admin_client, call):
    held(admin_client, call)
    assert admin_client.post(url(call, "stop"), {"delete": "yes"}).json()["recording"] == ""
    assert files(call) == []
    assert admin_client.get(url(call, "recording")).status_code == 404
    assert listed(admin_client, call) is None


def test_withdrawn_consent_counts_even_if_the_file_is_still_there(admin_client, call):
    held(admin_client, call)
    call.refresh_from_db()
    call.outcome = "consent_withdrawn"
    call.save()
    assert files(call) == ["call.wav", "transcript.jsonl"]
    assert admin_client.get(url(call, "recording")).status_code == 404
    assert listed(admin_client, call) is None


def test_a_call_whose_file_is_missing_offers_no_player(admin_client, call):
    held(admin_client, call)
    (voice.recording_folder(call) / "call.wav").unlink()
    assert admin_client.get(url(call, "recording")).status_code == 404
    assert listed(admin_client, call) is None


def test_only_those_who_may_hold_calls_may_hear_them(admin_client, client, call):
    held(admin_client, call)
    path = url(call, "recording")
    assert "/admin/login/" in client.get(path)["Location"]
    viewer = User.objects.create_user("viewer", is_staff=True)
    viewer.user_permissions.set(Permission.objects.filter(codename="view_voicecall"))
    client.force_login(viewer)
    assert client.get(path).status_code == 403
    assert listed(client, call) is None
    assert admin_client.post(path).status_code == 405
