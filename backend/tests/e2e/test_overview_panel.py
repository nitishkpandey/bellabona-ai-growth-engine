"""The admin's own start page in a real browser: the overview while the dashboard is not built.

Its numbers come from GET /api/v1/overview/. It starts
"./dev demo" with a database of its own, as the walkthrough does.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_overview_panel.py
"""

import json
import re

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    CRM,
    Operator,
    app,
    browser,
    offline,
    voice,
)

pytestmark = pytest.mark.e2e
API = CRM.replace("/admin/", "/api/v1/overview/")
NAMES = ("companies", "ready", "drafts", "qualified")
RETURN_TO_THE_TAB = "document.dispatchEvent(new Event('visibilitychange'))"


class StartPage:
    def __init__(self, page):
        self.page, self.asked = page, []
        page.on("request", lambda r: "/api/" in r.url and self.asked.append((r.method, r.url)))

    def open(self, until):
        self.page.goto(CRM)
        self.wait_for(until)

    def wait_for(self, text):
        self.page.locator("[data-status]", has_text=text).wait_for()

    def numbers(self):
        places = [self.page.locator(f"[data-count={name}] b") for name in NAMES]
        return tuple(int(place.inner_text()) for place in places)

    def real_answer(self):
        """What the server says now, asked with the browser's login."""
        return self.page.request.get(API).json()


@pytest.fixture(scope="module")
def operator(app, voice, browser):  # noqa: F811
    app.start(**voice, DASHBOARD_DIST="/not-built")
    return Operator(browser)


@pytest.fixture
def start(operator, browser):  # noqa: F811
    """A fresh browser window for every test. `operator` keeps the app running."""
    person = Operator(browser)
    yield StartPage(person.home())
    person.page.context.close()


def changed(answer, **values):
    (campaign,) = answer["campaigns"]
    return json.dumps({"campaigns": [{**campaign, **values}]})


def test_the_panel_shows_what_the_endpoint_answers(start):
    start.asked.clear()
    start.open("Numbers checked at")
    assert start.asked == [("GET", API)]
    assert start.numbers() == (5, 3, 18, 0)
    invented = changed(start.real_answer(), companies=4711, ready=4712, drafts=4713, qualified=4714)
    start.page.route(API, lambda route: route.fulfill(body=invented))
    start.open("Numbers checked at")
    assert start.numbers() == (4711, 4712, 4713, 4714)


@pytest.mark.parametrize("fault", ["no connection", "server error", "not JSON", "signed out"])
def test_the_page_stays_usable_when_the_endpoint_fails(start, fault):
    answers = {
        "no connection": lambda route: route.abort(),
        "server error": lambda route: route.fulfill(status=500, body="{}"),
        "not JSON": lambda route: route.fulfill(body="<html>"),
        "signed out": lambda route: route.fulfill(status=401, body='{"error": "Sign in first."}'),
    }
    start.page.route(API, answers[fault])
    start.open("The numbers could not be checked")
    assert start.numbers() == (5, 3, 18, 0)  # As the server wrote them.
    start.page.unroute(API)
    start.page.evaluate(RETURN_TO_THE_TAB)
    start.wait_for("Numbers checked at")
    start.page.get_by_role("link", name="Example Ahorn Software GmbH").first.click()
    start.page.wait_for_url("**/scoreresult/**")


def test_a_server_that_never_answers_is_reported(start):
    start.page.clock.install()
    start.open("Numbers checked at")
    held = []
    start.page.route(API, held.append)
    start.page.evaluate(RETURN_TO_THE_TAB)
    start.page.clock.run_for(9_000)
    assert "Numbers checked at" in start.page.locator("[data-status]").inner_text()
    start.page.clock.run_for(2_000)
    start.wait_for("The numbers could not be checked")
    assert start.numbers() == (5, 3, 18, 0)


def test_every_campaign_gets_its_own_numbers(start):
    (first,) = start.real_answer()["campaigns"]
    answer = {"campaigns": [{**first, "companies": 111}, {**first, "id": 999, "companies": 222}]}
    start.page.route(API, lambda route: route.fulfill(body=json.dumps(answer)))

    def with_a_second_campaign(route):
        page = route.fetch()
        before, section, rest = re.split(
            r"(<section data-campaign=.*?</section>)", page.text(), maxsplit=1, flags=re.S
        )
        copy = section.replace(f'data-campaign="{first["id"]}"', 'data-campaign="999"')
        route.fulfill(response=page, body=before + section + copy + rest)

    start.page.route(CRM, with_a_second_campaign)
    start.page.goto(CRM)
    start.page.locator("[data-status]", has_text="Numbers checked at").nth(1).wait_for()
    assert start.page.locator("[data-count=companies] b").all_inner_texts() == ["111", "222"]


def test_a_late_answer_does_not_replace_a_newer_one(start):
    start.open("Numbers checked at")
    real, held = start.real_answer(), []
    start.page.route(API, held.append)
    start.page.evaluate(RETURN_TO_THE_TAB)
    start.page.evaluate(RETURN_TO_THE_TAB)
    while len(held) < 2:
        start.page.wait_for_timeout(20)
    old, new = held
    new.fulfill(body=changed(real, companies=222))
    start.page.wait_for_function(
        "document.querySelector('[data-count=companies] b').textContent === '222'"
    )
    old.fulfill(body=changed(real, companies=111))
    start.page.wait_for_timeout(300)
    assert start.numbers()[0] == 222


@pytest.mark.parametrize(
    "other",
    [
        {"persona": "CFO"},
        {"city": "Bremen"},
        {"run_id": "another"},
        {"id": 999},
        {"drafts": None},  # The right to see drafts was withdrawn meanwhile.
    ],
)
def test_numbers_of_another_selection_are_never_shown(start, other):
    start.open("Numbers checked at")
    answer = changed(start.real_answer(), companies=999, **other)
    start.page.route(API, lambda route: route.fulfill(body=answer))
    start.page.evaluate(RETURN_TO_THE_TAB)
    start.wait_for("has changed since this page")
    assert start.numbers() == (5, 3, 18, 0)


def test_a_change_in_another_tab_is_noticed(start, operator):  # noqa: F811
    start.open("Numbers checked at")
    operator.change_campaign(persona="CFO")
    start.page.evaluate(RETURN_TO_THE_TAB)
    start.wait_for("has changed since this page")
    start.open("No saved run for Nürnberg, CFO.")
    assert start.page.locator("[data-count]").count() == 0
    operator.change_campaign(persona="HR")
    start.open("Numbers checked at")
    assert start.numbers() == (5, 3, 18, 0)


def test_a_double_click_makes_one_run(start):
    start.open("Numbers checked at")
    runs = f"{CRM.replace('/admin/', '/api/v1/leads/')}"
    before = len(start.page.request.get(runs).json()["runs"])
    button = start.page.get_by_role("button", name=re.compile("^Rank and draft"))
    button.click(click_count=2, no_wait_after=True)
    start.page.locator(".messagelist").wait_for()
    start.page.wait_for_timeout(500)
    assert len(start.page.request.get(runs).json()["runs"]) == before + 1
