"""A new installation: an honest empty dashboard, then real research in the same database.

It starts "./dev" with a new data folder, so ports 8000 and 8001 must be free. The research is the
five public companies of campaigns/sites.example.csv, in a second database of its own.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_first_start.py
"""

import subprocess
import sys

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    HOME,
    ROOT,
    App,
    Operator,
    browser,
    offline,
    voice,
)

pytestmark = pytest.mark.e2e
EMPTY = {"en": "No company is on file yet.", "de": "Noch ist keine Firma gespeichert."}


def test_empty_then_research_in_the_same_database(tmp_path, browser, voice):  # noqa: F811
    app = App(tmp_path, examples=False)
    research = {**app.env, "BACKEND_DB": str(tmp_path / "research.sqlite3")}
    for words in (
        ["migrate", "-v0"],
        ["import_campaign"],
        ["import_sites", "../campaigns/sites.example.csv"],
    ):
        command = [sys.executable, "manage.py", *words]
        subprocess.run(command, cwd=ROOT / "backend", env=research, check=True)  # noqa: S603
    try:
        app.start(**voice)
        person = Operator(browser)
        page = person.home()
        for width in (1360, 390):
            page.set_viewport_size({"width": width, "height": 900})
            for language, text in EMPTY.items():
                page.goto(f"{HOME}?lang={language}")
                page.get_by_text(text).wait_for()
                assert page.locator(".counts, .main").count() == 0  # No numbers, nothing to rank.
                wide = "document.documentElement.scrollWidth - window.innerWidth"
                assert page.evaluate(wide) <= 0
        page.goto(f"{HOME}?lang=en")
        for section in ("leads", "outreach", "voice", "creatives", "inbound"):
            page.goto(f"{HOME}{section}/")
            page.locator("[data-status]", has_text="hecked at").wait_for()
            assert "Example " not in person.text()
        app.press_ctrl_c()
        app._manage("import_research", str(tmp_path / "research.sqlite3"))
        app.start(**voice)
        page.goto(HOME)  # The login is still there.
        page.get_by_role("link", name="Open this saved run").wait_for()
        first = page.locator("[data-count=companies] b").inner_text()
        assert int(first) > 0 and "invented" not in person.text()
        app.press_ctrl_c()
        app.start(**voice)
        page.goto(HOME)
        page.locator("[data-count=companies] b").wait_for()
        assert page.locator("[data-count=companies] b").inner_text() == first
        assert person.outside == []
    finally:
        app.press_ctrl_c()
