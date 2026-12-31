"""Drafts, their review and simulated calls on the dashboard, in a real browser.

It starts "./dev demo" with a database of its own, as the walkthrough does. The dashboard must
be built: pnpm install, then pnpm build. A spoken call is tested in test_operator_walkthrough.py.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_dashboard_outreach.py
"""

import json
import re

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    CRM,
    HOME,
    Operator,
    app,
    browser,
    offline,
    operator,
    voice,
)

pytestmark = pytest.mark.e2e
API = CRM.replace("/admin/", "/api/v1/")


class Outreach:
    def __init__(self, page):
        self.page, self.errors = page, []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.sequences = page.request.get(f"{API}outreach/").json()["sequences"]

    def open(self, path):
        self.page.goto(f"{HOME}{path}")
        self.page.get_by_text("Checked at").wait_for()
        return self.page.locator("main").inner_text()

    def draft(self, sequence, place):
        return self.sequences[sequence]["drafts"][place]["id"]

    def status(self):
        return self.page.locator("[data-review]").inner_text()


@pytest.fixture
def outreach(operator, browser):  # noqa: F811
    person = Operator(browser)
    shown = Outreach(person.home())
    yield shown
    assert shown.errors == [] and person.outside == []
    person.page.context.close()


def test_the_list_says_what_it_leaves_out(outreach):
    seen = outreach.open("outreach/?city=Nürnberg&persona=HR&campaign=1")
    assert "Only drafts for Nürnberg, HR." in seen and "Nothing is ever sent" in seen
    assert "Invented example" in seen and "not a qualified lead" in seen
    assert outreach.page.locator(".sequence").count() == 3
    assert "No drafts here" in outreach.open("outreach/?city=Hamburg")
    outreach.page.get_by_role("link", name="Open the newest run").click()
    outreach.page.wait_for_url(f"{HOME}outreach/")
    outreach.page.locator(".sequence").first.wait_for()


def test_the_page_opens_with_one_line_for_each_employer_of_the_newest_run(outreach):
    seen = outreach.open("outreach/")
    rows = outreach.page.locator(".sequence")
    names = rows.locator("h2").all_inner_texts()
    assert [name.split(". ")[0] for name in names] == ["1", "2", "3"]
    assert "3 employers" in seen and "of 18 messages approved" in seen
    assert outreach.page.locator(".drafts a:visible").count() == 0
    rows.first.locator("summary").click()
    assert outreach.page.locator(".drafts a:visible").count() == 6


def test_a_draft_is_approved_and_can_be_rejected_later(outreach):
    outreach.open(f"outreach/{outreach.draft(1, 0)}/")
    assert outreach.status() == "Needs review"
    assert outreach.page.locator(".letter").inner_text().strip()
    for button, told, status in (
        ("Approve this text", "Approved. Nothing was sent.", "Approved (not sent)"),
        ("Reject this text", "Rejected.", "Rejected"),
    ):
        outreach.page.get_by_role("button", name=button).click()
        outreach.page.get_by_text(told, exact=True).wait_for()
        assert outreach.status() == status
        assert outreach.page.get_by_role("button", name=button).count() == 0
        outreach.page.reload()
        outreach.page.get_by_text("Checked at").wait_for()
        assert outreach.status() == status


def test_one_message_after_the_other_is_decided_without_the_list(outreach):
    page = outreach.page
    outreach.open(f"outreach/{outreach.draft(2, 0)}/")
    text, button = (
        page.locator(".letters").bounding_box(),
        page.locator(".review").first.bounding_box(),
    )
    warnings = page.locator(".unconfirmed").bounding_box()
    assert text["y"] + text["height"] <= button["y"] < warnings["y"]
    page.get_by_role("button", name="Approve this text").click()
    page.get_by_text("Approved. Nothing was sent.", exact=True).wait_for()
    here = page.url
    page.get_by_role("link", name="Next message").click()
    page.wait_for_url(lambda url: url != here)
    page.get_by_role("button", name="Approve this text").wait_for()
    assert page.url.endswith(f"outreach/{outreach.draft(2, 1)}/")
    assert outreach.status() == "Needs review"


def test_a_draft_says_for_whom_it_is(outreach):
    pk = outreach.draft(1, 0)
    said = outreach.page.request.get(f"{API}outreach/{pk}/").json()["draft"]["recipient"]
    assert said
    assert f"For: {said}" in outreach.open(f"outreach/{pk}/")
    name = said.split(",")[0]
    assert f"Guten Tag {name}," in outreach.page.locator(".letter").inner_text()
    assert f"Hello {name}," in outreach.page.locator(".translation").inner_text()
    outreach.page.get_by_text("Change the text").click()
    assert name not in outreach.page.locator("textarea").input_value()


def test_a_text_that_changed_meanwhile_is_shown_again_and_not_approved(outreach):
    pk = outreach.draft(1, 1)
    outreach.open(f"outreach/{pk}/")
    other = outreach.page.context.new_page()
    other.goto(f"{HOME}outreach/{pk}/")
    other.get_by_text("Change the text").click()
    other.get_by_label("Message").fill("Ein anderer Text.")
    other.get_by_role("button", name="Save the text").click()
    other.locator(".letter", has_text="Ein anderer Text.").wait_for()
    outreach.page.get_by_role("button", name="Approve this text").click()
    outreach.page.get_by_text("Nothing was saved. This draft was changed.").wait_for()
    assert outreach.status() == "Needs review"
    assert outreach.page.locator(".letter").inner_text().strip() == "Ein anderer Text."
    outreach.page.get_by_role("button", name="Approve this text").click()
    outreach.page.get_by_text("Approved. Nothing was sent.").wait_for()


def test_a_draft_with_unsaved_changes_cannot_be_approved_until_they_are_saved(outreach):
    page, pk = outreach.page, outreach.draft(1, 3)
    outreach.open(f"outreach/{pk}/")
    generated = page.locator(".letter").inner_text()
    approve = page.get_by_role("button", name="Approve this text")
    page.get_by_text("Change the text").click()
    page.get_by_label("Message").press_sequentially("Neu. ")
    page.get_by_text("You changed the text but did not save it.").wait_for()
    assert approve.is_disabled()
    assert page.get_by_role("button", name="Reject this text").is_disabled()
    page.get_by_role("button", name="Undo the change").click()
    assert approve.is_enabled()
    page.get_by_label("Message").fill("Von Hand geändert.")
    assert approve.is_disabled()
    page.reload()
    page.get_by_text("Checked at").wait_for()
    assert (page.locator(".letter").inner_text(), outreach.status()) == (generated, "Needs review")
    page.get_by_text("Change the text").click()
    page.get_by_label("Message").fill("Von Hand geändert.")
    page.get_by_role("button", name="Save the text").click()
    page.locator(".letter", has_text="Von Hand geändert.").wait_for()
    approve.click()
    page.get_by_text("Approved. Nothing was sent.").wait_for()
    page.reload()
    page.get_by_text("Checked at").wait_for()
    assert outreach.status() == "Approved (not sent)"
    assert page.locator(".letter p").inner_text() == "Von Hand geändert."


@pytest.mark.parametrize("fault", ["no connection", "server error", "no right"])
def test_a_decision_that_was_not_saved_is_never_called_saved(outreach, fault):
    pk = outreach.draft(1, 2)
    outreach.open(f"outreach/{pk}/")
    answers = {
        "no connection": lambda route: route.abort(),
        "server error": lambda route: route.fulfill(status=500, body=""),
        "no right": lambda route: route.fulfill(status=403, body='{"error": "No right."}'),
    }
    outreach.page.route(f"{API}outreach/{pk}/review/", answers[fault])
    outreach.page.get_by_role("button", name="Approve this text").click()
    outreach.page.get_by_text(
        re.compile("No clear answer came back|Nothing was saved. No right.")
    ).wait_for()
    assert outreach.status() == "Needs review"
    assert "Approved." not in outreach.page.locator(".letters ~ .review").inner_text()


def test_a_lost_answer_after_saving_shows_the_saved_state(outreach):
    pk = outreach.draft(1, 4)
    outreach.open(f"outreach/{pk}/")

    def save_and_drop(route):
        route.fetch()
        route.abort()

    outreach.page.route(f"{API}outreach/{pk}/review/", save_and_drop)
    outreach.page.get_by_role("button", name="Approve this text").click()
    outreach.page.get_by_text("No clear answer came back").wait_for()
    assert outreach.status() == "Approved (not sent)"


def test_an_approval_is_no_longer_reported_once_the_text_has_changed(outreach):
    pk = outreach.draft(1, 5)
    outreach.open(f"outreach/{pk}/")
    outreach.page.get_by_role("button", name="Approve this text").click()
    outreach.page.get_by_text("Approved. Nothing was sent.").wait_for()
    other = outreach.page.context.new_page()
    other.goto(f"{HOME}outreach/{pk}/")
    other.get_by_text("Change the text").click()
    other.get_by_label("Message").fill("Später geändert.")
    other.get_by_role("button", name="Save the text").click()
    other.locator(".letter", has_text="Später geändert.").wait_for()
    outreach.page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    outreach.page.get_by_role("article").get_by_text("Später geändert.").wait_for()
    assert outreach.status() == "Needs review"
    assert outreach.page.get_by_text("Approved. Nothing was sent.").count() == 0


def test_signing_out_meanwhile_says_that_nothing_was_saved(outreach):
    pk = outreach.draft(0, 5)
    outreach.open(f"outreach/{pk}/")
    lost = '{"error": "Sign in first."}'
    outreach.page.route(f"{API}**", lambda route: route.fulfill(status=401, body=lost))
    outreach.page.get_by_role("button", name="Approve this text").click()
    outreach.page.get_by_text("Nothing was saved. Sign in first.").wait_for()


def test_a_reader_gets_no_buttons(outreach):
    path = f"outreach/{outreach.draft(1, 3)}/"
    answer = outreach.page.request.get(f"{API}{path}").json()
    answer |= {"may_review": False, "may_edit": False}
    outreach.page.route(f"{API}{path}", lambda route: route.fulfill(body=json.dumps(answer)))
    assert "may read drafts but not review them" in outreach.open(path)
    assert outreach.page.locator(".review").count() == 0


def test_the_voice_page_starts_a_call_in_the_chosen_language(outreach):
    seen = outreach.open("voice/")
    assert "Nobody is called" in seen and "invented" in seen
    # The spoken language starts as that of the page and can be another one.
    assert outreach.page.get_by_role("radio", name="English").is_checked()
    outreach.page.get_by_role("button", name="Deutsch").click()
    assert outreach.page.get_by_role("radio", name="Deutsch").is_checked()
    outreach.page.get_by_role("radio", name="English").check()
    outreach.page.get_by_role("button", name="English").click()
    outreach.page.get_by_role("button", name="Start a simulated call for Nürnberg, HR").click()
    outreach.page.wait_for_url("**/talk/")
    assert outreach.page.locator("html").get_attribute("lang") == "en"
    seen = outreach.open("voice/")
    assert "English" in seen and "In progress" in seen
    outreach.page.get_by_role("link", name="Open the call page").first.click()
    outreach.page.wait_for_url("**/talk/")


def test_a_recording_that_is_gone_says_so(outreach):
    answer = outreach.page.request.get(f"{API}voice/").json()
    call = {"id": 7, "company": "Acme Office", "practises": None, "language": "en"}
    call |= {"outcome": "Refused", "next_action": "None", "summary": "", "booked_for": None}
    call |= {"created_at": "2026-12-30T10:00:00Z", "links": {"talk": None}}
    gone = call | {"id": 8, "recording": "/admin/outreach/voicecall/999999/talk/recording/"}
    answer |= {"total": 2, "calls": [gone, call | {"recording": None}]}
    outreach.page.route(f"{API}voice/", lambda route: route.fulfill(body=json.dumps(answer)))
    outreach.open("voice/")
    assert outreach.page.locator("audio").count() == 0  # Nothing is loaded before the click.
    outreach.page.get_by_role("button", name="Play the recording").click()  # Only one has it.
    outreach.page.get_by_text("The recording cannot be played.").wait_for()


@pytest.mark.parametrize("width", [320, 390, 1360])
def test_nothing_is_cut_off_at_any_width(outreach, width):
    outreach.page.set_viewport_size({"width": width, "height": 800})
    for path in ("outreach/", f"outreach/{outreach.draft(0, 0)}/", "voice/"):
        outreach.open(path)
        too_wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        assert outreach.page.evaluate(too_wide) == 0, path
