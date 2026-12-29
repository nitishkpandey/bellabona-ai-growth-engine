"""The ads and their release on the dashboard, in a real browser.

It starts "./dev demo" with a database of its own, as the walkthrough does. The dashboard must
be built: pnpm install, then pnpm build.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_dashboard_creatives.py
"""

import json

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
API = CRM.replace("/admin/", "/api/v1/creatives/")


class Ads:
    def __init__(self, page):
        self.page, self.errors = page, []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.ads = {ad["creative_id"]: ad["id"] for ad in self.listed()}

    def listed(self):
        return self.page.request.get(API).json()["creatives"]

    def open(self, name=""):
        path = f"{self.ads[name]}/" if name else ""
        self.page.goto(f"{HOME}creatives/{path}")
        self.page.get_by_text("Checked at").wait_for()
        if not name:  # The English ones are shown first.
            self.page.get_by_role("button", name="German ads (4)").click()
        return self.page.locator("main").inner_text()

    def change(self, ad, **values):
        """The page gets this ad with other values."""
        address = f"{API}{self.ads[ad]}/"
        answer = self.page.request.get(address).json()
        answer["creative"].update(values.pop("creative", {}))
        body = json.dumps({**answer, **values})
        self.page.route(address, lambda route: route.fulfill(body=body))

    def release(self):
        self.page.get_by_role("checkbox").check()
        self.page.get_by_role("button", name="Release this ad").click()


@pytest.fixture
def ads(operator, browser):  # noqa: F811
    person = Operator(browser)
    shown = Ads(person.home())
    yield shown
    assert shown.errors == [] and person.outside == []
    person.page.context.close()


def test_every_ad_is_shown_with_its_picture(ads):
    seen = ads.open()
    assert "No ad is published" in seen and "Vier Vorlieben. Ein Tisch." in seen
    pictures = ads.page.locator(".ads img")
    assert pictures.count() == 4
    for picture in pictures.all():
        picture.scroll_into_view_if_needed()
        assert picture.evaluate("image => image.decode().then(() => image.naturalWidth)") == 1080


def test_only_the_open_ad_is_released(ads):
    ads.open("TEST-HR-3")
    assert ads.page.get_by_role("button", name="Release this ad").is_disabled()
    ads.release()
    ads.page.get_by_text("Released by founder").wait_for()
    assert ads.page.get_by_role("button", name="Release this ad").count() == 0
    ads.page.reload()
    ads.page.get_by_text("Released by founder").wait_for()
    assert [ad["creative_id"] for ad in ads.listed() if ad["released"]] == ["TEST-HR-3"]


@pytest.mark.parametrize("fault", ["no connection", "refused"])
def test_a_release_that_was_not_saved_is_never_called_saved(ads, fault):
    address = f"{API}{ads.ads['TEST-HR-4']}/release/"
    body = '{"error": "Another account is signed in now."}'
    ads.page.route(
        address,
        lambda route: (
            route.abort() if fault == "no connection" else route.fulfill(status=409, body=body)
        ),
    )
    ads.open("TEST-HR-4")
    ads.release()
    told = "No clear answer" if fault == "no connection" else "Another account is signed in now."
    ads.page.get_by_text(told).wait_for()
    assert ads.page.locator("[data-review]").inner_text() == "Needs review"


def test_a_saved_release_is_reported_even_if_the_page_cannot_be_renewed(ads):
    ads.open("TEST-HR-4")
    address = f"{API}{ads.ads['TEST-HR-4']}/"
    ads.page.route(f"{address}release/", lambda route: route.fulfill(body="{}"))
    ads.page.route(address, lambda route: route.abort())
    ads.release()
    ads.page.get_by_text("Released. Nothing was published.").wait_for()
    assert ads.page.get_by_role("button", name="Release this ad").count() == 0


def test_a_picture_that_is_gone_is_explained_in_the_list(ads):
    ads.page.route("**/creativeversion/*/file/*", lambda route: route.fulfill(status=404))
    ads.open()
    ads.page.get_by_text("Picture not available").first.wait_for()


def test_another_account_never_inherits_the_confirmation(ads):
    """Somebody else signs in from another tab and comes back to this one."""
    ads.open("TEST-HR-4")
    ads.page.get_by_role("checkbox").check()
    ads.change("TEST-HR-4", user="somebody-else", name="Somebody Else")
    ads.page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    ads.page.locator("header", has_text="Somebody Else").wait_for()
    assert not ads.page.get_by_role("checkbox").is_checked()
    assert ads.page.get_by_role("button", name="Release this ad").is_disabled()


def test_missing_files_and_missing_rights_are_explained(ads):
    ads.change("TEST-HR-3", may_release=False, creative={"released": None})
    assert "may not release ads" in ads.open("TEST-HR-3")
    without_files = {"pictures": [], "missing_files": True, "results": None}
    ads.change("TEST-HR-4", may_release=False, creative=without_files)
    seen = ads.open("TEST-HR-4")
    assert "missing or were changed" in seen and "cannot be released here" in seen
    assert "recommendation" not in seen and ads.page.locator(".drawn img").count() == 0


def test_texts_are_shown_as_text(ads):
    text = "<img src=x onerror=alert(1)>"
    ads.change("TEST-HR-4", creative={"hook": text, "texts_to_check": [text]})
    assert text in ads.open("TEST-HR-4")


@pytest.mark.parametrize("width", [320, 390, 1360])
def test_nothing_is_cut_off_at_any_width(ads, width):
    ads.page.set_viewport_size({"width": width, "height": 800})
    for name in ("", "TEST-HR-1"):
        ads.open(name)
        too_wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        assert ads.page.evaluate(too_wide) == 0
