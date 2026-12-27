"""The call page: who may use it, what happens before consent, and what is stored."""

import io
import json
import sys
import wave
from pathlib import Path

import pytest
from django.conf import settings as project
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import CommandError
from django.urls import reverse

from outreach import calls, speech, understanding
from outreach.models import SimulatedBooking, VoiceCall
from outreach.understanding import Understanding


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
    monkeypatch.setattr(calls, "understand", lambda *args: meaning)
    return tools


@pytest.fixture
def call(campaign):
    return calls.create_call(campaign, "Musterwerk")


def url(call, name, **values):
    return reverse(f"admin:outreach_voicecall_{name}", kwargs={"pk": call.pk, **values})


def send(client, call, number, data=None):
    return client.post(
        url(call, "turn", number=number), data or recording(), content_type="audio/wav"
    )


def files(call):
    return sorted(p.name for p in calls.recording_folder(call).glob("*"))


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
    folder = calls.recording_folder(call)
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
    assert not calls.recording_folder(call).exists()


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
    assert call.site.company.name == "Musterbau (simulation)"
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
    with pytest.raises(understanding.ModelProblem):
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

    monkeypatch.setattr(understanding.urllib3, "request", request)
    monkeypatch.setattr(understanding.time, "sleep", lambda seconds: None)
    found = understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    assert found == Understanding(frozenset({"answer"}), attendance=90)
    address, options = sent[1]
    assert address == "http://127.0.0.1:11567/api/chat"
    assert options["json"]["model"] == config["ai"]["model"]
    assert options["timeout"].total == settings.VOICE["model_timeout_s"]
    answers.append(Answer(404))
    with pytest.raises(understanding.ModelProblem, match="not installed"):
        understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    answers += [Answer(503), Answer(503)]
    with pytest.raises(understanding.ModelProblem, match="503"):
        understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    settings.VOICE = {**settings.VOICE, "model_url": "https://models.example.com"}
    with pytest.raises(understanding.ModelProblem, match="this computer"):
        understanding.understand("Wie viele?", "Neunzig.", config["ai"])
    with pytest.raises(understanding.ModelProblem, match="no local model"):
        understanding.understand("Wie viele?", "Neunzig.", {"runtime": "hosted", "model": "x"})


@pytest.fixture
def model(monkeypatch):
    """Records how the preparation asks the model."""
    asked = []

    def understand(question, statement, ai, timeout_s=None):
        asked.append((ai, timeout_s))
        if model.problem:
            raise understanding.ModelProblem(model.problem)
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
