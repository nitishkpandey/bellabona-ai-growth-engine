"""The dashboard in a real browser: what it shows for an answer of GET /api/v1/overview/.

It starts "./dev demo" with a database of its own, as the walkthrough does. The dashboard must
be built: pnpm install, then pnpm build.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_dashboard.py
"""

import copy
import json
import re

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    CRM,
    HOME,
    LOGIN,
    Operator,
    app,
    browser,
    offline,
    operator,
    voice,
)

pytestmark = pytest.mark.e2e
API = CRM.replace("/admin/", "/api/v1/overview/")
NAMES = ("companies", "ready", "qualified", "drafts")
RETURN_TO_THE_TAB = "document.dispatchEvent(new Event('visibilitychange'))"
CHECKED = "Checked at"


class Dashboard:
    def __init__(self, page):
        self.page = page
        self.errors = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.real = page.request.get(API).json()

    def answer_with(self, body):
        text = body if isinstance(body, str) else json.dumps(body)
        self.page.unroute(API)
        self.page.route(API, lambda route: route.fulfill(body=text))

    def changed(self, **values):
        answer = copy.deepcopy(self.real)
        answer["campaigns"][0].update(values)
        return answer

    def open(self, until=CHECKED, address=HOME):
        self.page.goto(address)
        self.page.get_by_text(until).first.wait_for()

    def heading(self):
        return self.page.locator("h1").inner_text()

    def numbers(self):
        places = [self.page.locator(f"[data-count={name}] b") for name in NAMES]
        return tuple(int(place.inner_text()) for place in places)


@pytest.fixture
def dashboard(operator, browser):  # noqa: F811
    """A fresh browser window for every test. `operator` keeps the app running."""
    person = Operator(browser)
    shown = Dashboard(person.home())
    yield shown
    assert shown.errors == [] and person.outside == []
    person.page.context.close()


def test_a_known_answer_is_what_the_page_shows(dashboard):
    dashboard.open()
    assert (dashboard.heading(), dashboard.numbers()) == ("Nürnberg, HR", (5, 3, 0, 18))
    dashboard.answer_with(
        dashboard.changed(
            city="Musterstadt",
            persona="Prüferin",
            companies=4711,
            listed=4715,
            ready=4712,
            qualified=4713,
            drafts=4714,
            saved_at="2026-07-01T22:30:00+00:00",
        )
    )
    dashboard.open()
    assert "Download all 4715 as CSV" in dashboard.page.content()
    assert dashboard.heading() == "Musterstadt, Prüferin"
    assert dashboard.numbers() == (4711, 4712, 4713, 4714)
    assert "Saved run of 2 July 2026 at 00:30" in dashboard.page.locator("main").inner_text()


def test_the_first_look_explains_the_run_and_offers_one_action(dashboard):
    dashboard.open()
    seen = dashboard.page.locator("main").inner_text()
    assert "these employers are invented" in seen
    assert "Not a lead yet" in seen and "Research alone never reaches this" in seen
    assert dashboard.page.locator(".main").all_inner_texts() == ["Open this saved run"]
    dashboard.page.get_by_role("link", name="Open this saved run").click()
    dashboard.page.wait_for_url(f"**/dashboard/leads/{dashboard.real['campaigns'][0]['run_id']}/**")
    dashboard.page.get_by_role("link", name="Overview", exact=True).click()
    dashboard.page.wait_for_url(HOME)
    real_data = dashboard.changed(synthetic=False)
    dashboard.answer_with(real_data)
    dashboard.open()
    assert "invented" not in dashboard.page.locator("main").inner_text()


def test_loading_is_announced(dashboard):
    held = []
    dashboard.page.route(API, held.append)
    dashboard.open("Loading…")
    assert dashboard.page.locator("[data-count]").count() == 0


@pytest.mark.parametrize("fault", ["no connection", "server error", "not JSON", "other JSON"])
def test_a_failure_offers_another_try(dashboard, fault):
    answers = {
        "no connection": lambda route: route.abort(),
        "server error": lambda route: route.fulfill(status=500, body="{}"),
        "not JSON": lambda route: route.fulfill(body="<html>"),
        "other JSON": lambda route: route.fulfill(body="{}"),
    }
    dashboard.page.route(API, answers[fault])
    dashboard.open("This page could not be loaded")
    dashboard.page.unroute(API)
    dashboard.page.get_by_role("button", name="Try again").click()
    dashboard.page.get_by_text(CHECKED).wait_for()
    assert dashboard.numbers() == (5, 3, 0, 18)
    dashboard.page.route(API, answers[fault])  # Later the numbers stay, and say how old they are.
    dashboard.page.evaluate(RETURN_TO_THE_TAB)
    dashboard.page.get_by_text("This page could not be checked").wait_for()
    assert dashboard.numbers() == (5, 3, 0, 18)
    assert dashboard.page.get_by_text(CHECKED).count() == 0


def test_a_server_that_never_answers_is_reported(dashboard):
    dashboard.page.clock.install()
    held = []
    dashboard.page.route(API, held.append)
    dashboard.open("Loading…")
    dashboard.page.clock.run_for(9_000)
    assert dashboard.page.get_by_text("Loading…").count() == 1
    dashboard.page.clock.run_for(2_000)
    dashboard.page.get_by_text("This page could not be loaded").wait_for()


@pytest.mark.parametrize(
    ("status", "text"), [(401, "You are signed out"), (403, "Your account may not open this page")]
)
def test_without_access_nothing_stays_on_the_page(dashboard, status, text):
    dashboard.open()
    dashboard.page.route(API, lambda route: route.fulfill(status=status, body="{}"))
    dashboard.page.evaluate(RETURN_TO_THE_TAB)
    dashboard.page.get_by_text(text).wait_for()
    assert "Nürnberg" not in dashboard.page.locator("body").inner_text()
    assert "Example Ahorn" not in dashboard.page.content()


def test_signing_out_and_in_again_returns_to_the_dashboard(dashboard):
    dashboard.open()
    dashboard.page.get_by_role("button", name="Sign out").click()
    dashboard.page.wait_for_url("**/admin/logout/")
    dashboard.page.goto(HOME)
    dashboard.page.fill("#id_username", LOGIN["username"])
    dashboard.page.fill("#id_password", LOGIN["password"])
    dashboard.page.locator("[type=submit]").click()
    dashboard.page.wait_for_url(HOME)
    dashboard.page.get_by_text(CHECKED).wait_for()


def test_no_run_and_an_empty_run_look_different(dashboard):
    none = dict.fromkeys(("run_id", "saved_at", "synthetic", *NAMES))
    links = {**dashboard.real["campaigns"][0]["links"], "run": None, "drafts": None}
    dashboard.answer_with(
        dashboard.changed(state="no_saved_run", employers=[], links=links, **none)
    )
    dashboard.open()
    assert "No saved run for this city and persona yet" in dashboard.page.content()
    assert dashboard.page.locator("[data-count], table").count() == 0
    button = "Rank and draft for Nürnberg, HR"
    assert dashboard.page.locator(".main").all_inner_texts() == [button]
    zeros = dict.fromkeys(NAMES, 0)
    dashboard.answer_with(
        dashboard.changed(employers=[], notes=["No data source covers it."], **zeros)
    )
    dashboard.open()
    assert dashboard.numbers() == (0, 0, 0, 0)
    seen = dashboard.page.locator("main").inner_text()
    assert "no research on Nürnberg yet" in seen and "No data source covers it." in seen


def test_no_campaign_or_no_right_to_see_one(dashboard):
    dashboard.answer_with({**dashboard.real, "campaigns": []})
    dashboard.open()
    assert "There is no campaign yet" in dashboard.page.content()
    dashboard.answer_with({**dashboard.real, "campaigns": [], "may_see_campaigns": False})
    dashboard.open()
    assert "may not open campaigns" in dashboard.page.content()


def test_choosing_another_campaign_replaces_everything(dashboard):
    first = dashboard.real["campaigns"][0]
    employer = {**first["employers"][0], "name": "Example Zweite GmbH"}
    second = {**first, "id": 999, "city": "Bremen", "persona": "CFO", "employers": [employer]}
    second |= {"companies": 91, "ready": 92, "qualified": 93, "drafts": 94}
    dashboard.answer_with({**dashboard.real, "campaigns": [first, second]})
    dashboard.open()
    assert dashboard.numbers() == (5, 3, 0, 18)
    boxes = dashboard.page.locator(".counts").inner_text()
    assert "Not ready: 2." in boxes and "Employers: 3." in boxes
    dashboard.page.get_by_label("Campaign").select_option("999")
    assert (dashboard.heading(), dashboard.numbers()) == ("Bremen, CFO", (91, 92, 93, 94))
    assert dashboard.page.locator("tbody th a").all_inner_texts() == ["Example Zweite GmbH"]
    dashboard.page.reload()
    dashboard.page.get_by_text(CHECKED).wait_for()
    assert dashboard.heading() == "Bremen, CFO"


def reasons(rank, tied=1, facts=(), find_out=()):
    """An employer as the endpoint describes it."""
    return {
        "rank": rank,
        "points": 49.5,
        "tied": tied,
        "facts": [
            {"factor": "Size", "points": 14, "max": 20, "text": text, "source": source}
            | {"date": None}
            for text, source in facts
        ],
        "gap": None,
        "also": [],
        "open": list(find_out),
    }


@pytest.mark.parametrize("width", [320, 390, 1360])
def test_the_overview_says_why_the_first_employers_are_there(dashboard, width):
    first, second = dashboard.real["campaigns"][0]["employers"][:2]
    facts = [
        ("120 staff at this office", "https://example.com/" + "a" * 90),
        ("on-site work is documented", None),
        ("current signal: office move, 1 December 2026", "https://example.com/news"),
    ]
    find_out = ["Canteen", "Contact: HR"]
    rows = [first | reasons(1, 3, facts, find_out), second | reasons(2) | {"missing": "headcount"}]
    dashboard.answer_with(dashboard.changed(employers=rows))
    dashboard.page.set_viewport_size({"width": width, "height": 800})
    dashboard.open()
    one, two = dashboard.page.locator("table.employers tbody tr").all()
    seen = one.inner_text()
    for part in ("49.5/100", "shared by 3", *(text for text, _ in facts)):
        assert part.lower() in seen.lower(), part  # The page starts each fact with a capital.
    assert "Canteen, Contact: HR" in seen
    assert one.get_attribute("data-rank") == "1"
    links = [link.get_attribute("href") for link in one.locator("ul a").all()]
    assert links == [facts[0][1], facts[2][1]]
    # A run from before reasons were saved still names what is missing.
    assert "headcount" in two.inner_text() and "shared" not in two.inner_text()
    too_wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert dashboard.page.evaluate(too_wide) == 0


def test_a_late_answer_does_not_replace_a_newer_one(dashboard):
    dashboard.open()
    held = []
    dashboard.page.route(API, held.append)
    dashboard.page.evaluate(RETURN_TO_THE_TAB)
    dashboard.page.evaluate(RETURN_TO_THE_TAB)
    while len(held) < 2:
        dashboard.page.wait_for_timeout(20)
    old, new = held
    new.fulfill(body=json.dumps(dashboard.changed(city="Bremen", companies=222)))
    dashboard.page.get_by_role("heading", name="Bremen, HR").wait_for()
    old.fulfill(body=json.dumps(dashboard.changed(companies=111)))
    dashboard.page.wait_for_timeout(300)
    assert (dashboard.heading(), dashboard.numbers()[0]) == ("Bremen, HR", 222)


def test_a_change_in_another_tab_replaces_everything(dashboard, operator):  # noqa: F811
    dashboard.open()
    operator.change_campaign(persona="CFO")
    dashboard.page.evaluate(RETURN_TO_THE_TAB)
    dashboard.page.get_by_role("heading", name="Nürnberg, CFO").wait_for()
    assert dashboard.page.locator("[data-count], table").count() == 0
    operator.change_campaign(persona="HR")
    dashboard.page.evaluate(RETURN_TO_THE_TAB)
    dashboard.page.get_by_role("heading", name="Nürnberg, HR").wait_for()
    assert dashboard.numbers() == (5, 3, 0, 18)


@pytest.mark.parametrize("width", [320, 390, 768, 1360])
def test_nothing_is_cut_off_at_any_width(dashboard, width):
    dashboard.page.set_viewport_size({"width": width, "height": 800})
    dashboard.open()
    too_wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert dashboard.page.evaluate(too_wide) == 0
    dashboard.page.get_by_text(re.compile("^The next 2, with facts missing")).click()
    assert dashboard.page.evaluate(too_wide) == 0
    row = dashboard.page.get_by_role("row", name=re.compile("Example Distel Finanz AG"))
    assert "number of staff" in row.get_by_role("cell").last.inner_text()
    for link in dashboard.page.get_by_role("navigation").get_by_role("link").all():
        assert link.bounding_box()["height"] >= 44 and link.is_visible()


def test_the_keyboard_reaches_everything_in_order_and_shows_where_it_is(dashboard):
    dashboard.open()
    seen = []
    for _ in range(14):
        dashboard.page.keyboard.press("Tab")
        seen.append(
            dashboard.page.evaluate(
                "[document.activeElement.innerText.trim(),"
                " getComputedStyle(document.activeElement).outlineStyle]"
            )
        )
    assert [name for name, _ in seen] == [
        *("Skip to the content", "English", "Deutsch", "Sign out"),
        *("Overview", "Leads", "Outreach", "Voice", "Creatives", "Inbound"),
        *("Open this saved run", "Change city or persona", "Launch plan"),
        "drafts on file for HR",
    ]
    assert {outline for _, outline in seen} == {"solid"}


def test_a_missing_campaign_is_not_replaced_silently(dashboard):
    dashboard.open(address=f"{HOME}?campaign=4711")
    assert "The campaign in this address does not exist" in dashboard.page.content()
    assert dashboard.heading() == "Nürnberg, HR"


def test_the_forms_work_after_signing_in_again_in_another_tab(dashboard):
    dashboard.open()
    other = dashboard.page.context.new_page()
    other.goto(HOME)
    other.get_by_role("button", name="Sign out").click()
    other.wait_for_url("**/admin/logout/")
    other.goto(HOME)
    other.fill("#id_username", LOGIN["username"])
    other.fill("#id_password", LOGIN["password"])
    other.locator("[type=submit]").click()
    other.get_by_text(CHECKED).wait_for()
    dashboard.page.get_by_role("button", name="Rank and draft for Nürnberg, HR").click()
    dashboard.page.get_by_text("New run").wait_for()
    assert dashboard.page.url == f"{HOME}?campaign={dashboard.real['campaigns'][0]['id']}"


def test_a_double_click_makes_one_run_and_a_later_click_another(dashboard):
    page = dashboard.page

    def runs():
        return page.request.get(API.replace("/overview/", "/leads/")).json()["runs"]

    def click(times):
        dashboard.open()
        button = page.get_by_role("button", name="Rank and draft for Nürnberg, HR")
        button.click(click_count=times, no_wait_after=True)
        page.get_by_text(re.compile("New run for|was already made")).first.wait_for()
        page.wait_for_timeout(500)

    before = len(runs())
    click(times=2)
    assert len(runs()) == before + 1
    click(times=1)
    assert len(runs()) == before + 2
