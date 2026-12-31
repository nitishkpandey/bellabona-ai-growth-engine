"""From a ranked employer to a simulated call and back to its result, in both languages.

It starts "./dev" with a data folder of its own, as the walkthrough does, with scripted stand-ins
for the speech tools and the language model.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_practice_call.py
"""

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
NAME = "Example Ahorn Software GmbH"
LEADS = CRM.replace("/admin/", "/api/v1/leads/")
WIDER = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
# In the order in which the scripted speech answers: first the German call, then the English one.
GERMAN = {
    "Practise the call": "Gespräch für",
    "Practice for:": "Übung für:",
    "heading": "Das Qualifizierungsgespräch üben",
    "summary": "Zusammenfassung lesen",
    "play": "Aufnahme anhören",
    "people": "etwa 90",
}
ENGLISH = {
    "Practise the call": "Practise the call for",
    "Practice for:": "Practice for:",
    "heading": "Practise the qualification call",
    "summary": "Read the summary",
    "play": "Play the recording",
    "people": "about 90",
}


def lead(page):
    """The employer's rank, score and state, without the practice calls."""
    run = page.request.get(LEADS).json()["runs"][-1]
    detail = page.request.get(f"{LEADS}{run['id']}/").json()
    row = next(row for row in detail["employers"] if row["name"] == NAME)
    facts = page.request.get(f"{LEADS}{run['id']}/{row['id']}/").json()
    calls = facts["employer"].pop("practice")["calls"]
    return f"{HOME}leads/{run['id']}/{row['id']}/", facts, calls


@pytest.mark.parametrize(("language", "words", "number"), [("de", GERMAN, 1), ("en", ENGLISH, 2)])
def test_practise_for_an_employer_and_find_the_result_there(operator, language, words, number):  # noqa: F811
    page, errors = operator.home(), []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{HOME}?lang={language}")
    address, before, _ = lead(page)
    page.goto(address)
    page.get_by_text(words["heading"]).wait_for()
    operator.follow(page.get_by_role("button", name=words["Practise the call"]))
    shown = page.locator("main").inner_text()
    assert words["Practice for:"] in shown and NAME in shown and "Acme Office" in shown
    page.click("#begin")
    page.click("#agree")
    for turn in range(1, 5):
        page.wait_for_selector("#done:enabled")
        page.click("#done")
        page.wait_for_function(f"document.querySelectorAll('li.prospect').length === {turn}")
    page.wait_for_selector("#result:visible")
    operator.follow(page.get_by_role("link", name=NAME))
    page.get_by_text(words["heading"]).wait_for()
    rows = page.locator("#practice tbody tr")
    assert rows.count() == number
    rows.first.get_by_text(words["summary"]).click()
    seen = rows.first.inner_text()
    assert words["people"] in seen and "SIMULATION" in seen
    operator.note(f"practice-{language}", seen)
    rows.first.get_by_role("button", name=words["play"]).click()
    page.wait_for_function("document.querySelector('#practice audio').currentTime > 0")
    for width in (320, 1360):
        page.set_viewport_size({"width": width, "height": 1000})
        assert page.evaluate(WIDER) == 0
    _, after, calls = lead(page)
    assert len(calls) == number and calls[0]["practises"]["name"] == NAME
    assert after == before  # Neither the score nor the lead has changed.
    assert errors == [] and operator.outside == []
    page.goto(f"{HOME}?lang=en")  # As the other steps expect it.
