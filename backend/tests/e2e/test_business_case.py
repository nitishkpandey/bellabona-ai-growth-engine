"""The whole visit in a real browser. Playwright is not a project dependency, and Chrome must exist:

uv run --offline --with playwright==1.66.1 pytest -m e2e
"""

import re
from urllib.parse import urlencode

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
            width, height = SIZES.get(size, (size, 900))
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


WIDTHS = [320, 375, 390, 768, 1024, 1440]
CONTRAST = """() => {
  const parse = c => c.match(/[\\d.]+/g).map(Number);
  const light = ([r, g, b]) => [r, g, b].map(v => v / 255)
    .map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
  const weak = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let seen = 0;
  while (walk.nextNode()) {
    const box = walk.currentNode.parentElement;
    if (!walk.currentNode.data.trim() || !box.checkVisibility()) continue;
    if (box.closest(".trap, script")) continue;
    let ground = box;
    const clear = e => (parse(getComputedStyle(e).backgroundColor)[3] ?? 1) === 0;
    while (ground && clear(ground)) ground = ground.parentElement;
    const a = light(parse(getComputedStyle(box).color));
    const b = light(ground ? parse(getComputedStyle(ground).backgroundColor) : [255, 255, 255]);
    const ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    seen++;
    if (ratio < 4.5) weak.push([walk.currentNode.data.trim(), ratio]);
  }
  return [seen, weak];
}"""


def address(base, path="/", **changes):
    from inbound.forms import SETTINGS

    return f"{base}{path}?{urlencode({**SETTINGS['examples'], **changes})}"


def fits(page):
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.parametrize("width", WIDTHS)
def test_every_page_fits_and_can_be_read(browse, live_server, width):
    page = browse(width)
    longest = {"headcount": "999999", "working_days": "31", "allowance_per_meal": "999.99"}
    for link in (
        live_server.url,
        address(live_server.url),
        address(live_server.url, **longest),
        address(live_server.url, headcount="0", canteen_fixed="x"),
        address(live_server.url, "/bericht/"),
        f"{live_server.url}/danke/",
    ):
        page.goto(link)
        assert fits(page), link
        seen, weak = page.evaluate(CONTRAST)
        assert seen > 5
        assert weak == [], link
    assert page.outside == []


@pytest.mark.parametrize("width", WIDTHS)
def test_three_options_stand_side_by_side_or_stacked(browse, live_server, width):
    page = browse(width)
    page.goto(address(live_server.url))
    for kind in (".option", ".cost"):
        boxes = [page.locator(kind).nth(n).bounding_box() for n in range(3)]
        assert page.locator(kind).count() == 3
        assert all(b["x"] >= 0 and b["x"] + b["width"] <= width for b in boxes)
        assert len({round(b["width"]) for b in boxes}) == 1
        assert len({round(b["y"]) for b in boxes}) == (1 if width >= 768 else 3)
    field = page.locator("#calc_headcount").bounding_box()
    assert field["height"] == (52 if width >= 768 else 48)


def test_the_font_and_colours_of_the_brand_are_used(browse, live_server):
    page = browse(1440)
    loaded = []
    page.on("response", lambda r: loaded.append((r.url, r.status)))
    page.goto(address(live_server.url))
    page.evaluate("document.fonts.ready")
    assert (f"{live_server.url}/schrift/figtree.ttf", 200) in loaded
    assert page.evaluate("[...document.fonts].map(f => [f.family, f.status])") == [
        ["Figtree", "loaded"]
    ]
    style = "(e, name) => getComputedStyle(e)[name]"
    for place, name, value in (
        ("h1", "fontSize", "60px"),
        ("h1", "fontWeight", "500"),
        ("#ergebnis h2", "fontSize", "48px"),
        (".lime", "backgroundColor", "rgb(229, 255, 166)"),
        (".cost:not(.lowest)", "backgroundColor", "rgb(2, 73, 48)"),
        (".cost.lowest", "backgroundColor", "rgb(231, 254, 101)"),
        ("#rechner button", "backgroundColor", "rgb(29, 5, 5)"),
    ):
        assert page.locator(place).first.evaluate(style, name) == value


def test_the_keyboard_reaches_everything_and_shows_where_it_is(browse, live_server):
    page = browse("desktop", reduced_motion="reduce")
    page.goto(address(live_server.url))
    assert page.evaluate("getComputedStyle(document.documentElement).scrollBehavior") == "auto"
    reached = []
    for _ in range(40):
        page.keyboard.press("Tab")
        now = page.evaluate(
            """() => { const e = document.activeElement, s = getComputedStyle(e);
            if (e === document.body) return null;
            return [e.id || e.textContent.trim(), s.outlineStyle, parseFloat(s.outlineWidth)]; }"""
        )
        if now is None or now[0] in reached:  # Past the last control.
            break
        assert now[1:] == ["solid", 3], now
        reached.append(now[0])
    assert reached[0] == "Zum Inhalt"
    wanted = ["calc_headcount", "calc_allowance_per_meal", "Bericht zum Drucken öffnen", "id_name"]
    places = [reached.index(name) for name in [*wanted, "id_email", "Anfrage speichern"]]
    assert places == sorted(places)
    assert "id_website" not in reached


def test_an_error_is_in_view_and_leads_to_its_field(browse, live_server):
    page = browse("phone", reduced_motion="reduce")
    page.goto(live_server.url)
    page.locator("#calc_participation").fill("101")
    page.get_by_role("button", name="Kosten vergleichen").click()
    summary = page.locator(".problems")
    assert 0 <= summary.bounding_box()["y"] < 100  # Scrolled there, not merely visible.
    summary.get_by_role("link").click()
    assert page.evaluate("document.activeElement.id") == "calc_participation"


def test_the_printed_report_has_no_controls_and_works_in_grey(browse, live_server):
    page = browse("desktop")
    page.goto(address(live_server.url, "/bericht/"))
    assert page.get_by_role("button", name="Drucken").is_visible()
    page.emulate_media(media="print")
    assert page.locator("a:visible, button:visible").count() == 0
    assert "Niedrigste Kosten" in page.locator(".cost.lowest").inner_text()
    borders = "e => getComputedStyle(e).borderTopWidth"
    assert page.locator(".cost.lowest").evaluate(borders) == "3px"
    assert page.locator(".cost:not(.lowest)").first.evaluate(borders) == "1px"


def test_without_javascript_there_is_no_dead_print_button(browse, live_server):
    page = browse("desktop", java_script_enabled=False)
    page.goto(address(live_server.url, "/bericht/"))
    assert not page.locator("#drucken").is_visible()
    assert "Druckfunktion des Browsers" in page.locator("noscript").inner_text()
