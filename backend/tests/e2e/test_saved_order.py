"""From the overview to the first ten of a saved run, their evidence and their drafts.

The order on every page is the one saved with the chosen run. In English and German, for two
personas and two cities, with the invented employers of the tests.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_saved_order.py
"""

import os
import re
from pathlib import Path

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    HOME,
    app,
    browser,
    offline,
    operator,
    voice,
)

pytestmark = pytest.mark.e2e
WORDS = {
    "en": {
        "run": "Open this saved run",
        "why": re.compile(r"The first \d+ and why"),
        "gap": "Biggest gap:",
        "source": "example.com",
        "drafts": "drafts for this run",
        "none": "Among the first ten, but without drafts:",
        "unready": "not ready: ",
        "checked": "Checked at",
    },
    "de": {
        "run": "Diesen Lauf öffnen",
        "why": re.compile(r"Die ersten \d+ und warum"),
        "gap": "Größte Lücke:",
        "source": "example.com",
        "drafts": "Entwürfe für diesen Lauf",
        "none": "Unter den ersten zehn, aber ohne Entwürfe:",
        "unready": "nicht fertig: ",
        "checked": "Geprüft",
    },
}
AHORN, BIRKE, CELESTA = (
    f"Example {name} GmbH" for name in ("Ahorn Software", "Birke Beratung", "Celesta Medien")
)
FICHTE = "Example Fichte Logistik GmbH"


def follow_the_order(operator, language, points):  # noqa: F811
    """Walk from the overview to the drafts. Returns the drafted employers in their order."""
    words, page = WORDS[language], operator.page
    page.goto(f"{HOME}?lang={language}")
    page.locator("[data-status]").wait_for()
    page.get_by_role("link", name=words["run"]).first.click()
    page.get_by_role("heading", name=words["why"]).wait_for()
    run = page.url.rstrip("/").rsplit("/", 1)[1]
    top = page.locator(".top ol > li")
    names = top.locator("h3 a").all_inner_texts()
    assert top.locator(".rank").all_inner_texts() == [str(n + 1) for n in range(len(names))]
    table = page.locator("table tbody th a").all_inner_texts()
    assert table[: len(names)] == names
    first = top.first
    assert f"{points}/100" in first.locator("p").first.inner_text()
    assert words["gap"] in first.inner_text()
    assert first.get_by_role("link", name=words["source"]).count() >= 1
    for width in (390, 1360):
        page.set_viewport_size({"width": width, "height": 900})
        wide = "document.documentElement.scrollWidth - window.innerWidth"
        assert page.evaluate(wide) <= 0
        if folder := os.environ.get("WALKTHROUGH_PICTURES"):
            name = f"order-{language}-{width}-{names[0].split()[1]}.png"
            page.screenshot(path=Path(folder) / name, full_page=True)
    first.locator("h3 a").click()
    page.get_by_role("heading", name=names[0]).wait_for()
    assert run in page.url and page.get_by_role("link", name="example.com").count() >= 1
    page.go_back()
    page.get_by_role("link", name=words["drafts"]).click()
    page.locator(".sequence").first.wait_for()
    assert f"run={run}" in page.url
    drafted = page.locator(".sequence h2").all_inner_texts()
    note = page.locator(".note", has_text=words["none"])
    left_out = note.locator("li").all_inner_texts() if note.count() else []
    assert all(words["unready"] in text for text in left_out)
    # Everybody among the first ten is either drafted or explained, each in the saved place.
    shown = sorted([*drafted, *left_out], key=lambda text: int(text.split(".")[0]))
    assert [text.split(". ")[1].split(":")[0] for text in shown] == names
    return [text.split(". ")[1] for text in drafted]


def test_the_saved_order_is_the_same_on_every_page(operator):  # noqa: F811
    operator.home()
    for language in WORDS:
        assert follow_the_order(operator, language, 69) == [AHORN, BIRKE, CELESTA]
    hr = operator.page.url
    operator.page.goto(f"{HOME}?lang=en")

    operator.change_campaign(persona="CFO")
    operator.refresh()
    for language in WORDS:  # Celesta has the only finance contact, and moves up.
        assert follow_the_order(operator, language, 61) == [AHORN, CELESTA, BIRKE]
    operator.page.goto(f"{HOME}?lang=en")

    operator.change_campaign(persona="HR", city="Bremen")
    operator.refresh()
    for language in WORDS:
        assert follow_the_order(operator, language, 34) == [FICHTE]

    operator.page.goto(hr)  # The first run keeps its own order.
    operator.page.locator(".sequence").first.wait_for()
    names = [t.split(". ")[1] for t in operator.page.locator(".sequence h2").all_inner_texts()]
    assert names == [AHORN, BIRKE, CELESTA]
    operator.page.goto(f"{HOME}?lang=en")
