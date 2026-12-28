"""The script of the simulated call in a real browser, with a fake microphone and fake speech.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_voice_page.py
"""

import re

import pytest

from engines.outreach_engine import voice
from tests.integration.test_voice_page import call, speech_tools, url  # noqa: F401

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
