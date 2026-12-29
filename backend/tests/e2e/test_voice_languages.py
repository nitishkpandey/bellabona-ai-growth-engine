"""The call page in English and German: the same steps in a real browser, with scripted speech.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_voice_languages.py
"""

import pytest

from engines.outreach_engine import voice
from engines.outreach_engine.understanding import Understanding
from outreach.models import SimulatedBooking
from tests.e2e.test_voice_page import LATE_PERMISSION, agree, offline, page  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]
TRACKS = """
const ask = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
window.opened = [];
navigator.mediaDevices.getUserMedia = async (wish) => {
  const stream = await ask(wish); window.opened.push(...stream.getTracks()); return stream;
}; 0
"""
ALL_OFF = "window.opened.every((track) => track.readyState === 'ended')"


@pytest.fixture(params=["en", "de"])
def language(request):
    return request.param


@pytest.fixture
def call(campaign, language):
    return voice.create_call(campaign, "Musterwerk", language)


@pytest.fixture
def say(page, speech_tools, monkeypatch, language):  # noqa: F811
    """One spoken turn. The model's reading comes with it, as in the typed tests."""

    def turn(english, german, intents="answer", **facts):
        meaning = Understanding(frozenset(intents.split()), **facts)
        monkeypatch.setattr(voice, "understand", lambda *args, **options: meaning)
        speech_tools["heard"] = english if language == "en" else german
        count = page.locator("li.assistant").count()
        page.wait_for_selector("#done:enabled")
        page.click("#done")
        page.wait_for_function(f"document.querySelectorAll('li.assistant').length > {count}")
        return page.locator("li.assistant").last.inner_text()

    page.evaluate(TRACKS)
    return turn


def reread(call):  # noqa: F811
    call.refresh_from_db()
    return call


def test_a_whole_call_ends_with_a_summary_in_its_language(page, call, say, language):  # noqa: F811
    english = language == "en"
    agree(page)
    say("We have ninety employees.", "Wir sind neunzig Leute.", attendance=90)
    say("We already use a delivery service.", "Wir haben einen Lieferdienst.", lunch="delivery")
    say("Yes, that is my job.", "Ja, das bin ich.", decides="yes")
    say("Okay.", "Okay.", "confirm")
    assert (reread(call).outcome, SimulatedBooking.objects.count()) == ("open", 0)
    say("Yes, exactly that time works.", "Ja, genau dieser Termin passt.", "confirm")
    page.wait_for_selector("#result:visible")
    shown = page.inner_text("#summary")
    assert ("about 90" if english else "etwa 90") in shown
    assert ("Lunch today: delivery" if english else "Mittagessen heute: Lieferdienst") in shown
    assert (reread(call).outcome, SimulatedBooking.objects.count()) == ("booked", 1)
    assert "about 90" in call.summary and "Lunch today: delivery" in call.summary
    assert page.evaluate(ALL_OFF)


def test_no_before_the_recording_never_opens_the_microphone(page, call, say):  # noqa: F811
    page.click("#begin")
    page.click("#disagree")
    page.wait_for_selector("#result:visible")
    assert reread(call).outcome == "no_consent"
    assert page.evaluate("window.opened.length") == 0
    assert not voice.recording_folder(call).exists()


def test_unclear_consent_ends_and_deletes(page, call, say):  # noqa: F811
    agree(page)
    say("Are you recording this?", "Zeichnen Sie das auf?")
    assert reread(call).state["paused"]
    for _ in range(3):  # Asked again twice. After the third try it counts as a no.
        assert voice.recording_folder(call).exists()
        say("I suppose so.", "Meinetwegen.")
    page.wait_for_function(ALL_OFF)
    assert reread(call).outcome == "consent_withdrawn"
    assert not voice.recording_folder(call).exists()


def test_do_not_hang_up_goes_on_and_the_microphone_off_stops(page, call, say, language):  # noqa: F811
    agree(page)
    reply = say("Please don't hang up.", "Bitte legen Sie nicht auf.", "refuse")
    assert ("still here" if language == "en" else "noch da") in reply
    page.wait_for_selector("#done:enabled")
    assert reread(call).outcome == "open" and not page.evaluate(ALL_OFF)
    say("Turn the microphone off.", "Machen Sie das Mikrofon aus.")
    page.wait_for_function(ALL_OFF)
    assert reread(call).outcome == "consent_withdrawn"
    assert not voice.recording_folder(call).exists()


@pytest.mark.parametrize("button", ["#stop", "#delete"])
def test_the_buttons_turn_the_microphone_off(page, call, say, button):  # noqa: F811
    agree(page)
    say("We have ninety employees.", "Wir sind neunzig Leute.", attendance=90)
    page.wait_for_selector("#done:enabled")
    page.click(button)
    page.wait_for_selector("#result:visible")
    assert page.evaluate(ALL_OFF)
    deleted = button == "#delete"
    assert reread(call).outcome == ("consent_withdrawn" if deleted else "stopped")
    assert voice.recording_folder(call).exists() != deleted


def test_a_late_permission_leaves_the_microphone_off(page, call):  # noqa: F811
    agree(page)
    page.reload()
    page.evaluate(LATE_PERMISSION)
    page.click("#resume")
    page.wait_for_function("typeof window.allow === 'function'")
    page.click("#stop")
    page.wait_for_selector("#result:visible")
    page.evaluate("window.allow()")
    page.wait_for_function("window.late")
    page.wait_for_function("window.late.getTracks().every((t) => t.readyState === 'ended')")


def test_a_refused_microphone_is_explained(page, call, language):  # noqa: F811
    page.evaluate(
        "navigator.mediaDevices.getUserMedia = async () => "
        "{ throw new DOMException('x', 'NotAllowedError'); }; 0"
    )
    page.click("#begin")
    page.click("#agree")
    text = "did not allow the microphone" if language == "en" else "nicht freigegeben"
    page.wait_for_selector(f"#status:has-text('{text}')")
    assert reread(call).outcome == "stopped"
