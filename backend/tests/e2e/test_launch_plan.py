"""The one-page plan in a real browser: it fits on A4 and nothing is cut off or overlaps."""

import json

import pytest

from planning import report

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]
A4 = {"width": 794, "height": 1123}  # 210 x 297 mm at 96 dpi.
CHECK = """() => {
  const page = document.body.getBoundingClientRect();
  const parts = [...document.body.children].map(e => e.getBoundingClientRect());
  const outside = [...document.body.querySelectorAll('*')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.right > page.right || r.bottom > page.bottom + 0.5 || e.scrollWidth > e.clientWidth + 1
      && getComputedStyle(e).display !== 'inline';
  }).map(e => e.outerHTML.slice(0, 120));
  return {
    outside,
    tooTall: document.body.scrollHeight - document.body.clientHeight,
    overlaps: parts.slice(1).filter((r, i) => r.top < parts[i].bottom).length,
    font: document.fonts.check('12px Figtree'),
    smallest: Math.min(...[...document.querySelectorAll('p,td,th,h2,h3')]
      .map(e => parseFloat(getComputedStyle(e).fontSize))),
  };
}"""


@pytest.fixture(autouse=True)
def offline():
    """The browser needs its own local connection. Requests by the page are checked below."""


@pytest.fixture
def browser(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    with playwright.sync_playwright() as tool:
        browser = tool.chromium.launch(channel="chrome")
        yield browser
        browser.close()


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("case", ["as planned", "target 30", "other city", "60 days"])
def test_m6_14_one_page_without_clipping(browser, tmp_path, run_command, config, case, language):
    config["city"] = "Musterstadt an der Beispielach"
    other = tmp_path / "campaign.json"
    other.write_text(json.dumps(config), encoding="utf-8")
    options = {
        "as planned": {},
        "target 30": {"target": "30"},
        "other city": {"campaign": other},
        "60 days": {"days": "60"},
    }[case]
    run_command("build_launch_plan", output=tmp_path / "plan", language=language, **options)
    page = browser.new_page(viewport=A4)
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.goto((tmp_path / "plan" / report.FILES[0]).as_uri())
    page.evaluate("document.fonts.ready")
    found = page.evaluate(CHECK)
    page.close()
    assert found["outside"] == []
    assert (found["tooTall"], found["overlaps"], found["font"]) == (0, 0, True)
    assert found["smallest"] >= 9.3  # 7 pt
    assert [url for url in requests if not url.startswith(("file:", "data:"))] == []
