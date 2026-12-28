"""The whole visit in a real browser. Playwright is not a project dependency, and Chrome must exist:

uv run --offline --with playwright==1.66.1 pytest -m e2e
"""

import re

import pytest

from inbound.models import FollowUpTask, Lead

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.django_db(transaction=True),
    pytest.mark.urls("inbound.urls"),
]
SIZES = {"phone": (375, 740), "desktop": (1280, 900)}


@pytest.fixture(autouse=True)
def offline():
    """The browser needs this computer's own address. Every other request is refused below."""


@pytest.fixture
def browse(live_server, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    with playwright.sync_playwright() as tool:
        browser = tool.chromium.launch(channel="chrome")

        def open_page(size, **options):
            width, height = SIZES[size]
            context = browser.new_context(viewport={"width": width, "height": height}, **options)
            page = context.new_page()
            page.outside = []

            def only_here(route):
                if route.request.url.startswith(live_server.url):
                    route.continue_()
                else:
                    page.outside.append(route.request.url)
                    route.abort()

            page.route("**/*", only_here)
            return page

        yield open_page
        browser.close()


@pytest.mark.parametrize("size", SIZES)
def test_a_visitor_compares_prints_and_asks(browse, live_server, size, campaign, tmp_path):
    page = browse(size)
    page.goto(f"{live_server.url}/?creative_id=SIM-07")
    page.get_by_label("Mitarbeitende am Standort").first.fill("1.000")
    page.get_by_role("button", name=campaign.offer_cta).click()
    # 1000 x 60 % x 50 % x 20 = 6000 meals, x 3 = 18,000
    assert "18.000,00" in page.locator("#ergebnis table").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    amounts = page.locator("#ergebnis td strong")
    boxes = [amounts.nth(n).bounding_box() for n in range(3)]
    assert amounts.count() == 3
    assert all(b["x"] >= 0 and b["x"] + b["width"] <= SIZES[size][0] for b in boxes)
    assert not page.locator("#id_website").is_visible() or (
        page.locator("#id_website").bounding_box()["x"] < 0
    )
    page.get_by_role("link", name="Bericht zum Drucken öffnen").click()
    pdf = page.pdf(prefer_css_page_size=True)
    assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 1
    page.get_by_role("link", name="Zahlen ändern").click()
    page.get_by_label("Name").fill("Erika Beispiel")
    page.get_by_label("Unternehmen").fill("Musterwerk Test GmbH")
    page.get_by_label("E-Mail").fill("erika@example.com")
    page.get_by_role("button", name="Anfrage speichern").dblclick()
    page.wait_for_url(re.compile(r"/danke/"), timeout=5000)
    lead = Lead.objects.get()
    assert (lead.creative_id, lead.headcount) == ("SIM-07", 1000)
    assert FollowUpTask.objects.count() == 1
    assert page.outside == []


def test_it_works_without_javascript(browse, live_server):
    page = browse("phone", java_script_enabled=False)
    page.goto(live_server.url)
    page.get_by_role("button", name="Kosten vergleichen").click()
    assert "3.600,00" in page.locator("#ergebnis table").inner_text()


def test_the_longest_report_still_fits_one_page(browse, live_server):
    from inbound.forms import SETTINGS

    values = {**SETTINGS["examples"], "headcount": "999999", "attendance": "99.9"}
    values |= {"participation": "99.9", "working_days": "31", "canteen_fixed": "9999999.99"}
    page = browse("desktop")
    page.goto(f"{live_server.url}/bericht/?" + "&".join(f"{k}={v}" for k, v in values.items()))
    pdf = page.pdf(prefer_css_page_size=True)
    assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 1
