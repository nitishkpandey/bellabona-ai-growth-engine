"""A request from the public calculator and its follow-up on the dashboard, in a real browser.

It starts "./dev demo" with a database of its own, as the walkthrough does. The dashboard must
be built: pnpm install, then pnpm build.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_dashboard_inbound.py
"""

import json
import re
from datetime import date

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    CRM,
    FORM,
    HOME,
    Operator,
    app,
    browser,
    offline,
    operator,
    voice,
)

pytestmark = pytest.mark.e2e
API = CRM.replace("/admin/", "/api/v1/inbound/")
COMPANY = "Testfirma Dashboard"


class Inbound:
    def __init__(self, page):
        self.page, self.errors = page, []
        page.on("pageerror", lambda error: self.errors.append(str(error)))

    def answer(self):
        return self.page.request.get(API).json()

    def open(self):
        self.page.goto(f"{HOME}inbound/")
        self.page.get_by_text("Checked at").wait_for()
        return self.page.locator("main").inner_text()

    def state(self):
        return self.page.locator("[data-task]").inner_text()


@pytest.fixture
def inbound(operator, browser):  # noqa: F811
    person = Operator(browser)
    shown = Inbound(person.home())
    yield shown
    assert shown.errors == [] and person.outside == []
    person.page.context.close()


@pytest.fixture
def request_on_file(inbound):
    if inbound.answer()["requests"]:
        return
    page = inbound.page
    page.goto(f"{FORM}?creative_id=TEST-HR-1")
    page.get_by_label("Mitarbeitende am Standort").first.fill("80")
    page.get_by_role("button", name="Kosten fürs Team vergleichen").click()
    page.fill("#id_company", COMPANY)
    page.fill("#id_name", "Test Person")
    page.fill("#id_email", "test@example.com")
    for box in page.locator("form input[type=checkbox]").all():
        box.check()
    page.get_by_role("button", name="Anfrage speichern").click()
    page.wait_for_url(re.compile("/danke/"))


def test_an_empty_list_says_how_to_begin(inbound):
    assert "No requests yet" in inbound.open()
    link = inbound.page.get_by_role("link", name="Open the calculator page")
    assert link.get_attribute("href") == f"{FORM}?lang=en"


def test_a_request_is_followed_up_and_opened_again(inbound, request_on_file):
    inbound.open()
    inbound.page.get_by_text("Contact and origin").click()
    seen = inbound.page.locator("main").inner_text()
    for part in (COMPANY, "Test Person", "test@example.com", "80", "TEST-HR-1", "Shown until"):
        assert part in seen
    due = date.fromisoformat(inbound.answer()["requests"][0]["delete_on"])
    assert f"Shown until {due.day} {due:%B %Y}" in seen
    assert inbound.page.locator("tbody tr").count() == 1 and inbound.state() == "Open"
    for button, state in (("Mark as done", "Done"), ("Open again", "Open")):
        inbound.page.get_by_role("button", name=f"{button}: {COMPANY}").click()
        inbound.page.locator("[data-task]", has_text=state).wait_for()
        inbound.page.reload()
        inbound.page.get_by_text("Checked at").wait_for()
        assert inbound.state() == state


def test_a_request_is_counted_for_the_ad_that_brought_it(inbound, request_on_file):
    inbound.open()
    row = inbound.page.locator("[data-ad='TEST-HR-1']")
    assert row.locator("b").inner_text() == "1"
    row.get_by_role("link").click()  # To the ad itself.
    inbound.page.get_by_text("Checked at").wait_for()
    assert "TEST-HR-1" in inbound.page.locator("main").inner_text()
    inbound.page.goto(f"{HOME}creatives/")
    inbound.page.get_by_role("button", name=re.compile("German ads")).click()
    card = inbound.page.locator("li", has_text="TEST-HR-1").first
    assert "Calculator requests: 1" in card.inner_text()
    assert inbound.page.locator("[data-requests]").count() == 1


@pytest.mark.parametrize("fault", ["no connection", "refused"])
def test_a_change_that_was_not_saved_is_never_shown_as_done(inbound, request_on_file, fault):
    body = '{"error": "Another account is signed in now."}'
    inbound.page.route(
        f"{API}tasks/**",
        lambda route: (
            route.abort() if fault == "no connection" else route.fulfill(status=409, body=body)
        ),
    )
    inbound.open()
    inbound.page.get_by_role("button", name="Mark as done").click()
    told = "No clear answer" if fault == "no connection" else "Another account is signed in now."
    inbound.page.get_by_text(told).wait_for()
    assert inbound.state() == "Open"


def test_what_a_visitor_typed_is_shown_as_text(inbound, request_on_file):
    answer = inbound.answer()
    text = "<img src=x onerror=alert(1)>"
    answer["requests"][0].update(company=text, name=text, creative_id=text)
    answer["may_follow_up"] = False
    inbound.page.route(API, lambda route: route.fulfill(body=json.dumps(answer)))
    inbound.open()
    inbound.page.get_by_text("Contact and origin").click()
    assert inbound.page.locator("main").inner_text().count(text) == 3
    assert inbound.page.get_by_role("button", name="Mark as done").count() == 0


@pytest.mark.parametrize("width", [320, 390, 800, 1360])
def test_nothing_is_cut_off_at_any_width(inbound, request_on_file, width):
    answer = inbound.answer()
    answer["requests"][0].update(company="F" * 90, name="N" * 90, email=f"{'e' * 90}@example.com")
    inbound.page.route(API, lambda route: route.fulfill(body=json.dumps(answer)))
    inbound.page.set_viewport_size({"width": width, "height": 800})
    inbound.open()
    too_wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert inbound.page.evaluate(too_wide) == 0
