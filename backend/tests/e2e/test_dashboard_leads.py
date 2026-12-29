"""Saved runs, one run and one employer on the dashboard, in a real browser.

It starts "./dev demo" with a database of its own, as the walkthrough does. The dashboard must
be built: pnpm install, then pnpm build.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_dashboard_leads.py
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
LEADS = f"{HOME}leads/"
API = CRM.replace("/admin/", "/api/v1/leads/")


class Leads:
    def __init__(self, page):
        self.page, self.errors = page, []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.list = page.request.get(API).json()
        self.run = self.list["runs"][-1]["id"]
        self.detail = page.request.get(f"{API}{self.run}/").json()
        self.first = self.detail["employers"][0]["id"]

    def open(self, address, until="Checked at"):
        self.page.goto(address)
        self.page.get_by_text(until).first.wait_for()
        return self.page.locator("main").inner_text()

    def answer(self, path, body):
        text = json.dumps(body)
        self.page.unroute(f"{API}{path}")
        self.page.route(f"{API}{path}", lambda route: route.fulfill(body=text))

    def follow(self, name):
        self.page.get_by_role("link", name=name).first.click()
        self.page.wait_for_load_state()
        self.page.get_by_text("Checked at").wait_for()


@pytest.fixture
def leads(operator, browser):  # noqa: F811
    person = Operator(browser)
    shown = Leads(person.home())
    yield shown
    assert shown.errors == [] and person.outside == []
    person.page.context.close()


def test_from_the_list_to_an_employer_and_back_to_the_same_campaign(leads):
    seen = leads.open(LEADS)
    assert "Research-ready is not a lead yet" in seen
    leads.page.get_by_text("What the columns mean").click()
    assert "Research alone never reaches" in leads.page.locator("main").inner_text()
    assert "Invented examples" in seen
    leads.follow("Nürnberg, HR")
    assert leads.page.url == f"{LEADS}{leads.run}/"
    leads.follow("Example Ahorn Software GmbH")
    assert leads.page.url == f"{LEADS}{leads.run}/{leads.first}/"
    leads.follow("Back to Nürnberg, HR")
    assert leads.page.url == f"{LEADS}{leads.run}/"
    leads.follow("Overview of this campaign")
    assert leads.page.url == f"{HOME}?campaign={leads.detail['run']['campaign']}"
    assert leads.page.locator("h1").inner_text() == "Nürnberg, HR"
    leads.page.go_back()
    leads.page.get_by_text("Checked at").wait_for()
    assert leads.page.locator("tbody tr").count() == 5


def test_the_run_page_shows_the_answer(leads):
    run = {**leads.detail["run"], "city": "Musterstadt", "companies": 4711, "ready": 4712}
    run |= {"qualified": 4713, "drafts": 4714}
    answer = {**leads.detail, "run": run, "warning": "Only a part was read."}
    leads.page.route(f"{API}{leads.run}/", lambda route: route.fulfill(body=json.dumps(answer)))
    seen = leads.open(f"{LEADS}{leads.run}/")
    assert leads.page.locator("h1").inner_text() == "Musterstadt, HR"
    for part in ("4711 employers", "4712 offices research-ready", "4713 qualified", "4714 drafts"):
        assert part in re.sub(r"\s+", " ", seen)
    assert "Only a part was read." in seen


def test_an_employer_answers_two_separate_questions(leads):
    seen = leads.open(f"{LEADS}{leads.run}/{leads.first}/")
    ready, lead = leads.page.locator(".questions section").all()
    assert "Ready to prepare outreach?" in ready.inner_text()
    assert "Research-ready" in ready.inner_text() and "buyer authority" in ready.inner_text()
    assert "A qualified lead?" in lead.inner_text() and "0 of 100" in lead.inner_text()
    source = leads.page.locator("a[href='https://example.com/example-ahorn/canteen']")
    assert source.inner_text().startswith("example.com")
    assert source.get_attribute("rel") == "noopener noreferrer"
    assert "these employers are invented" in seen
    assert "office or hr vacancy" in seen and "office_or" not in seen


def test_empty_unranked_and_hidden_values_are_told_apart(leads):
    first = leads.list["runs"][-1]
    runs = [
        {**first, "id": "a", "ranked": False},
        {**first, "id": "b", "ranked": False, "companies": 0, "ready": 0, "drafts": 0},
        {**first, "id": "c", "qualified": None, "synthetic": None},
    ]
    answer = json.dumps({**leads.list, "runs": runs, "total": 150})
    leads.page.route(API, lambda route: route.fulfill(body=answer))
    seen = leads.open(LEADS)
    unranked, empty, hidden = leads.page.locator("tbody tr").all()
    assert "Not ranked" in unranked.inner_text()
    assert "None on file" in empty.inner_text() and "Not ranked" not in empty.inner_text()
    assert "Not visible to you" in hidden.inner_text() and "Invented" not in hidden.inner_text()
    assert "newest 3 of 150 runs" in seen
    leads.page.unroute(API)
    leads.open(f"{LEADS}{leads.run}/")
    export = leads.page.get_by_role("link", name="Download as CSV").get_attribute("href")
    table = leads.page.request.get(CRM.replace("/admin/", "") + export)
    assert table.headers["content-type"].startswith("text/csv")
    nothing = json.dumps({**leads.list, "runs": [], "total": 0})
    leads.page.route(API, lambda route: route.fulfill(body=nothing))
    assert "No run is saved yet" in leads.open(LEADS)


def test_a_hidden_research_order_is_not_called_unranked(leads):
    run = {**leads.detail["run"], "ranked": None, "ready": None}
    rows = [{**row, "state": None, "missing": None} for row in leads.detail["employers"]]
    one = leads.page.request.get(f"{API}{leads.run}/{leads.first}/").json()
    one = {**one, "run": run, "employer": {**one["employer"], **rows[0], "research": None}}
    pages = {f"{leads.run}/": {**leads.detail, "run": run, "employers": rows}}
    pages[f"{leads.run}/{leads.first}/"] = one
    for path, answer in pages.items():
        leads.answer(path, answer)
        seen = leads.open(f"{LEADS}{path}")
        assert "Not visible to you" in seen
        assert "Not ranked" not in seen and "never put in research order" not in seen


@pytest.mark.parametrize(
    ("eligibility", "reason", "heading"),
    [
        ("eligible", "Meets every eligibility rule", "The place fits"),
        ("exclude", "40 staff at this site is below the minimum", "Why it is excluded"),
        ("review", "Staff at this site is unknown", "Open questions"),
    ],
)
def test_the_reasons_stand_under_the_right_heading(leads, eligibility, reason, heading):
    path = f"{leads.run}/{leads.first}/"
    one = leads.page.request.get(f"{API}{path}").json()
    one["employer"] |= {"eligibility": eligibility, "eligibility_reasons": [reason]}
    leads.answer(path, one)
    leads.open(f"{LEADS}{path}")
    _, lead = leads.page.locator(".questions section").all()
    assert lead.locator("h3").first.inner_text() == heading
    assert lead.locator("li").first.inner_text() == reason


def test_several_offices_of_one_employer_are_explained(leads):
    run = {**leads.detail["run"], "companies": 1}
    leads.answer(f"{leads.run}/", {**leads.detail, "run": run})
    seen = re.sub(r"\s+", " ", leads.open(f"{LEADS}{leads.run}/"))
    assert "1 employers 5 offices 3 offices research-ready" in seen


def test_without_the_right_a_person_can_sign_out_and_runs_are_no_links(leads):
    first = {**leads.list["runs"][-1], "companies": None}
    leads.answer("", {**leads.list, "runs": [first]})
    leads.open(LEADS)
    assert leads.page.get_by_role("rowheader", name="Nürnberg, HR").count() == 1
    assert leads.page.get_by_role("link", name="Nürnberg, HR").count() == 0
    leads.page.unroute(API)
    leads.page.route(API, lambda route: route.fulfill(status=403, body="{}"))
    leads.open(LEADS, "Your account may not open this page")
    leads.page.get_by_role("button", name="Sign out").click()
    leads.page.wait_for_url("**/admin/logout/")


def test_an_unknown_run_and_a_lost_connection_are_explained(leads):
    leads.open(f"{LEADS}00000000-0000-4000-8000-000000000000/", "This does not exist")
    leads.page.route(API, lambda route: route.abort())
    leads.open(LEADS, "This page could not be loaded")
    leads.page.unroute(API)
    leads.page.get_by_role("button", name="Try again").click()
    leads.page.get_by_text("Checked at").wait_for()


@pytest.mark.parametrize("width", [320, 390, 1360])
def test_nothing_is_cut_off_at_any_width(leads, width):
    leads.page.set_viewport_size({"width": width, "height": 800})
    for address in (LEADS, f"{LEADS}{leads.run}/", f"{LEADS}{leads.run}/{leads.first}/"):
        leads.open(address)
        too_wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        assert leads.page.evaluate(too_wide) == 0, address
        current = leads.page.locator("nav [aria-current]")
        assert current.all_inner_texts() == ["Leads"]
