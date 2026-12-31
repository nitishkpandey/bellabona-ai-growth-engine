"""The script of the simulated call in a real browser, with a fake microphone and fake speech.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_voice_page.py
"""

import re
from datetime import timedelta

import pytest

from engines.outreach_engine import voice
from integrations.voice import speech
from tests.integration.test_voice_page import call, recording, speech_tools, url  # noqa: F401

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]
BROKEN_SOUND = "AudioContext.prototype.decodeAudioData = async () => { throw new Error('Ton'); }; 0"


@pytest.fixture(autouse=True)
def offline():
    """The browser needs this computer's own address."""


@pytest.fixture
def page(live_server, admin_client, call, monkeypatch):  # noqa: F811
    from playwright.sync_api import sync_playwright

    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "1")  # Playwright runs an event loop here.
    flags = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=flags)
        context = browser.new_context()
        session = admin_client.cookies["sessionid"].value
        context.add_cookies([{"name": "sessionid", "value": session, "url": live_server.url}])
        page = context.new_page()
        page.set_default_timeout(10_000)
        page.goto(live_server.url + url(call, "talk"))
        yield page
        browser.close()


def agree(page):
    page.click("#begin")
    page.click("#agree")
    page.wait_for_selector("#done:enabled")


def test_a_playback_failure_never_sends_the_answer_again(page, call):  # noqa: F811
    sent = []
    page.on("request", lambda r: "/turn/" in r.url and sent.append((r.url, r.post_data_buffer)))
    page.evaluate(BROKEN_SOUND)
    agree(page)
    page.click("#done")
    page.wait_for_selector("li.prospect")
    page.wait_for_selector("#done:enabled")
    page.wait_for_timeout(300)
    assert [re.search(r"turn/(\d+)", address)[1] for address, _ in sent] == ["1"]
    call.refresh_from_db()
    assert (call.state["turn"], call.outcome) == (1, "open")


def test_a_failed_stop_is_shown_and_can_be_repeated(page, call):  # noqa: F811
    agree(page)
    page.route("**/stop/", lambda route: route.abort())
    page.click("#stop")
    page.wait_for_function("document.getElementById('status').textContent.includes('nicht')")
    assert page.is_visible("#stop")
    call.refresh_from_db()
    assert call.outcome == "open"
    page.unroute("**/stop/")
    page.click("#stop")
    page.wait_for_selector("text=Das Gespräch wurde beendet.")
    call.refresh_from_db()
    assert call.outcome == "stopped"


def test_a_failed_no_is_shown_and_can_be_repeated(page, call):  # noqa: F811
    page.click("#begin")
    page.route("**/consent/", lambda route: route.abort())
    page.click("#disagree")
    page.wait_for_function("document.getElementById('status').textContent.includes('nicht')")
    page.unroute("**/consent/")
    page.click("#disagree")
    page.wait_for_selector("text=Es wird nichts aufgezeichnet.")
    call.refresh_from_db()
    assert call.outcome == "no_consent"
    assert not voice.recording_folder(call).exists()


def test_a_reloaded_call_goes_on_or_ends(page, call):  # noqa: F811
    agree(page)
    page.click("#done")
    page.wait_for_selector("li.prospect")
    page.reload()
    page.click("#resume")
    page.wait_for_selector("#done:enabled")
    page.click("#done")
    page.wait_for_selector("li.prospect")
    call.refresh_from_db()
    assert call.state["turn"] == 2
    page.reload()
    page.click("#stop")
    page.wait_for_selector("text=Das Gespräch wurde beendet.")
    call.refresh_from_db()
    assert call.outcome == "stopped"


SOUNDS = """
window.sounds = [];
const start = AudioBufferSourceNode.prototype.start, stop = AudioBufferSourceNode.prototype.stop;
AudioBufferSourceNode.prototype.start = function () {
  sounds.push({ stopped: false, ended: false });
  this.sound = sounds.at(-1);
  this.addEventListener("ended", () => { this.sound.ended = true; });
  start.call(this);
};
AudioBufferSourceNode.prototype.stop = function () {
  if (this.sound) this.sound.stopped = true;  // It may have started before this was here.
  stop.call(this);
};
0
"""


@pytest.mark.parametrize("button", ["#stop", "#delete"])
def test_ending_the_call_cuts_the_sentence_off(page, call, monkeypatch, button):  # noqa: F811
    """The agent speaks for 30 seconds. The button must silence it at once."""
    speak = speech.say

    def long(text, path, **options):
        speak(text, path, **options)
        path.write_bytes(recording(30))

    page.click("#begin")
    page.wait_for_selector("#agree")
    monkeypatch.setattr(speech, "say", long)
    page.evaluate(SOUNDS)
    page.click("#agree")
    page.wait_for_function("sounds.length === 1")
    assert not page.evaluate("sounds[0].ended")
    page.click(button)
    page.wait_for_function("sounds[0].stopped && sounds[0].ended", timeout=1000)
    page.wait_for_selector("#result:not([hidden])")
    page.wait_for_timeout(500)
    assert page.evaluate("sounds.length") == 1  # Nothing is spoken afterwards.
    call.refresh_from_db()
    assert call.outcome == ("stopped" if button == "#stop" else "consent_withdrawn")


def test_ending_the_call_also_silences_the_first_words(page, call, monkeypatch):  # noqa: F811
    """Somebody agrees while the disclosure is still spoken, and then ends the call."""
    speak = speech.say

    def long(text, path, **options):
        speak(text, path, **options)
        path.write_bytes(recording(30))

    monkeypatch.setattr(speech, "say", long)
    page.evaluate(SOUNDS)
    page.click("#begin")
    page.wait_for_function("sounds.length === 1")
    page.click("#agree")
    page.wait_for_function("sounds.length === 2")
    assert page.evaluate("sounds[0].stopped")  # Never two voices at once.
    page.click("#stop")
    page.wait_for_function("sounds.every((s) => s.stopped && s.ended)", timeout=1000)


def test_an_answer_that_arrives_after_the_button_stays_silent(page, call):  # noqa: F811
    agree(page)
    page.evaluate(SOUNDS)
    waiting = []
    page.route("**/turn/1/", waiting.append)
    page.click("#done")
    page.wait_for_function("document.getElementById('done').disabled")
    while not waiting:
        page.wait_for_timeout(50)
    page.click("#stop")
    page.wait_for_selector("text=Das Gespräch wurde beendet.")
    status = page.inner_text("#status")
    waiting[0].continue_()
    page.wait_for_timeout(700)
    assert page.evaluate("sounds.length") == 0
    assert page.inner_text("#status") == status


LATE_PERMISSION = """
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = (wish) => new Promise((resolve) => {
  window.allow = async () => { window.late = await real(wish); resolve(window.late); };
}); 0
"""


def test_a_permission_after_the_stop_leaves_the_microphone_off(page, call):  # noqa: F811
    agree(page)
    page.reload()
    page.evaluate(LATE_PERMISSION)
    page.click("#resume")
    page.wait_for_function("typeof window.allow === 'function'")
    page.click("#stop")
    page.wait_for_selector("text=Das Gespräch wurde beendet.")
    page.evaluate("window.allow()")
    page.wait_for_function("window.late")
    page.wait_for_timeout(200)
    assert page.evaluate("window.late.getTracks().every((t) => t.readyState === 'ended')")
    assert page.is_disabled("#done")


def test_the_delete_button_ends_the_call_and_removes_the_recording(page, call):  # noqa: F811
    agree(page)
    page.click("#done")
    page.wait_for_selector("li.prospect")
    page.wait_for_selector("#done:enabled")
    page.click("#delete")
    page.wait_for_selector("text=Aufnahme gelöscht")
    call.refresh_from_db()
    assert call.outcome == "consent_withdrawn"
    assert not voice.recording_folder(call).exists()


DISMISSED_FIRST = """
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
window.asked = 0;
navigator.mediaDevices.getUserMedia = (wanted) => {
  window.asked += 1;
  if (window.asked > 1) return real(wanted);
  return new Promise((_, refuse) => {
    window.dismiss = () => refuse(new DOMException("dismissed", "NotAllowedError"));
  });
};
0
"""


def test_a_finished_call_can_be_played_until_it_is_deleted(page, call):  # noqa: F811
    agree(page)
    assert not page.is_visible("#player")
    page.click("#stop")
    page.wait_for_selector("#player:visible")  # Without a reload.
    (voice.recording_folder(call) / "call.wav").write_bytes(recording(30))
    page.reload()
    page.wait_for_function("document.getElementById('player').duration === 30")
    page.evaluate("document.getElementById('player').play()")
    page.wait_for_function("document.getElementById('player').currentTime > 0")
    page.evaluate("document.getElementById('player').currentTime = 20")
    page.wait_for_function("document.getElementById('player').currentTime > 20")
    page.click("#delete")
    page.wait_for_selector("#recording", state="hidden")
    assert page.evaluate("document.getElementById('player').paused")
    assert page.get_attribute("#player", "src") is None
    page.reload()
    assert not page.is_visible("#player")
    assert not voice.recording_folder(call).exists()


def test_the_player_goes_on_when_the_same_result_arrives_again(page, call):  # noqa: F811
    agree(page)
    page.click("#stop")
    page.wait_for_selector("#player:visible")
    (voice.recording_folder(call) / "call.wav").write_bytes(recording(30))
    page.reload()
    page.wait_for_function("document.getElementById('player').duration === 30")
    page.evaluate("document.getElementById('player').currentTime = 20")
    page.evaluate("showRecording(document.getElementById('player').getAttribute('src'))")
    page.wait_for_timeout(300)
    assert page.evaluate("document.getElementById('player').currentTime") == 20


def test_a_dismissed_question_after_the_stop_does_not_bring_the_call_back(page, call):  # noqa: F811
    agree(page)
    page.reload()
    page.evaluate(DISMISSED_FIRST)
    page.click("#resume")
    page.wait_for_function("window.asked === 1")
    page.click("#stop")
    page.wait_for_selector("text=Das Gespräch wurde beendet.")
    page.evaluate("window.dismiss()")
    page.wait_for_timeout(300)
    assert not page.is_enabled("#resume")
    assert "beendet" in page.inner_text("#status")


def held_until(page, address):
    """Requests to this address wait until the test lets them through."""
    held = []
    page.route(address, held.append)

    def wait():
        while not held:
            page.wait_for_timeout(50)
        return held[0]

    return wait


def test_a_question_that_arrives_after_the_stop_is_not_asked(page, call):  # noqa: F811
    agree(page)
    call.refresh_from_db()
    call.consent_at -= timedelta(days=1)  # Left open since yesterday, so it is asked again.
    call.save()
    page.reload()
    question = held_until(page, "**/disclosure/")
    page.click("#begin")
    late = question()
    page.click("#delete")
    page.wait_for_selector("#result:not([hidden])")
    late.continue_()
    page.wait_for_timeout(500)
    assert not page.is_visible("#agree")


def test_a_deletion_by_the_last_statement_is_shown(page, call, speech_tools):  # noqa: F811
    agree(page)
    speech_tools["heard"] = "Bitte löschen Sie die Aufnahme."
    statement = held_until(page, "**/turn/1/")
    page.click("#done")
    late = statement()
    page.click("#stop")
    page.wait_for_selector("text=Das Gespräch wurde beendet.")
    late.continue_()
    page.wait_for_function(
        "document.getElementById('outcome').textContent.includes('zurückgezogen')"
    )
    call.refresh_from_db()
    assert call.outcome == "consent_withdrawn"


def opened_again_since_yesterday(page, call):  # noqa: F811
    """Its consent has expired, so "End the call" stands beside the question for a new one."""
    agree(page)
    call.refresh_from_db()
    call.consent_at -= timedelta(days=1)
    call.save()
    page.reload()
    page.evaluate(COUNTS_MICROPHONES)
    page.click("#begin")
    page.wait_for_selector("#agree")


COUNTS_MICROPHONES = """
const open = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
window.opened = 0;
navigator.mediaDevices.getUserMedia = (wanted) => { window.opened += 1; return open(wanted); };
0
"""


@pytest.mark.parametrize("button", ["#stop", "#delete"])
def test_a_yes_still_on_its_way_never_opens_the_microphone(page, call, button):  # noqa: F811
    opened_again_since_yesterday(page, call)
    consent = held_until(page, "**/consent/")
    page.click("#agree")
    late = consent()
    page.click(button)
    page.wait_for_selector("#result:not([hidden])")
    late.continue_()
    page.wait_for_timeout(500)
    assert page.evaluate("window.opened") == 0
    assert not page.is_visible("#agree")


def test_a_no_that_fails_after_the_stop_asks_nothing_again(page, call):  # noqa: F811
    opened_again_since_yesterday(page, call)
    consent = held_until(page, "**/consent/")
    page.click("#disagree")
    late = consent()
    page.click("#delete")
    page.wait_for_selector("#result:not([hidden])")
    shown = page.inner_text("#status")
    late.abort()
    page.wait_for_timeout(500)
    assert not page.is_visible("#agree")
    assert page.inner_text("#status") == shown


@pytest.mark.parametrize("button", ["#stop", "#delete"])
def test_the_question_leaves_with_the_call(page, call, button):  # noqa: F811
    opened_again_since_yesterday(page, call)
    assert page.is_visible("#agree")
    page.click(button)
    page.wait_for_selector("#result:not([hidden])")
    assert not page.is_visible("#agree") and not page.is_visible("#disagree")
    assert page.evaluate("window.opened") == 0


def test_a_late_end_does_not_undo_what_the_deletion_shows(page, call):  # noqa: F811
    agree(page)
    held = []
    page.route("**/stop/", lambda route: route.continue_() if held else held.append(route))
    page.click("#stop")
    page.wait_for_function("document.getElementById('controls').hidden")
    page.click("#delete")
    page.wait_for_selector("#result:not([hidden])")
    shown = page.inner_text("#status")
    held[0].continue_()
    page.wait_for_timeout(500)
    assert page.inner_text("#status") == shown and not page.is_visible("#delete")
