"""Every page that can be reached by clicking, in both languages, with everything unfolded.

No page is listed here by hand: the test starts on the overview and follows each link. It fails
for a dead link, a way into the raw tables, a technical word, a word in the wrong language and a
button that nobody has written down below.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_every_page.py
"""

import json
import os
import re
from pathlib import Path

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    CRM,
    FORM,
    HOME,
    ROOT,
    Operator,
    app,
    browser,
    offline,
    operator,
    voice,
)

pytestmark = pytest.mark.e2e
SITE = CRM.replace("/admin/", "")
OF_EACH_KIND = 2  # Pages that differ only in their number are alike.
ADMIN_PAGES = r"/admin/(outreach/voicecall/\d+/talk/|crm/campaign/\d+/launch-plan/|campaign/.*)"
# A raw name such as office_or_hr_vacancy, a run's long number, a date as 2026-12-29, JSON.
TECHNICAL = (
    r"\b[a-z]+_[a-z_]+\b|[0-9a-f]{8}-[0-9a-f]{4}-|\b\d{4}-\d\d-\d\d\b|\{\"|undefined|\bNone,|NaN"
)

# Small words that only one of the two languages has.
ONLY = {
    "en": r"\b(the|and|with|from|this|are|not|your|nobody)\b",
    "de": r"\b(der|die|das|und|nicht|ist|wird|für|oder|keine|noch)\b",
}

# What a person can press, and the test that presses it. Buttons that appear later, for example
# after the first click on "Erase this person" or during a call, are in those tests too.
# The call in this test is spoken in English, so its button is English on German pages too.
BUTTONS = {
    ("English", "English"): "test_languages.py",
    ("Deutsch", "Deutsch"): "test_languages.py",
    ("Sign out", "Abmelden"): "test_dashboard_leads.py",
    ("Rank and draft", "Sortieren und entwerfen"): "test_operator_walkthrough.py",
    ("Save", "Speichern"): "test_operator_walkthrough.py",
    ("Approve this text", "Diesen Text freigeben"): "test_operator_walkthrough.py",
    ("Reject this text", "Diesen Text ablehnen"): "test_dashboard_outreach.py",
    ("Save the text", "Text speichern"): "test_dashboard_outreach.py",
    ("Erase this person", "Diese Person löschen"): "test_every_page.py",
    ("Start a simulated call", "Simuliertes Gespräch"): "test_operator_walkthrough.py",
    ("Practise the call", "Gespräch"): "test_practice_call.py",
    ("English ads (1)", "Englische Anzeigen (1)"): "test_every_page.py",
    ("German ads (4)", "Deutsche Anzeigen (4)"): "test_dashboard_creatives.py",
    ("Release this ad", "Diese Anzeige freigeben"): "test_operator_walkthrough.py",
    ("Mark as done", "Als erledigt markieren"): "test_operator_walkthrough.py",
    ("Delete this request", "Diese Anfrage löschen"): "test_every_page.py",
    ("Start the call", "Start the call"): "test_voice_page.py",
    ("Compare costs", "Kosten fürs Team vergleichen"): "test_operator_walkthrough.py",
    ("Save the request", "Anfrage speichern"): "test_operator_walkthrough.py",
}

READ = """() => {
  document.querySelectorAll("details").forEach((one) => { one.open = true; });
  const page = document.documentElement.lang.slice(0, 2);
  const texts = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode, near = node.parentElement;
    if (near.closest("script, style, [hidden], textarea")) continue;
    if (!near.checkVisibility()) continue;
    const spoken = (near.closest("[lang]")?.lang || page).slice(0, 2);
    const text = node.textContent.trim();
    if (text) texts.push([text, spoken]);
  }
  const name = (one) => (one.getAttribute("aria-label") || one.innerText || one.value).trim();
  return {
    language: page,
    texts,
    links: [...document.querySelectorAll("a[href]")].map((one) => one.href),
    buttons: [...document.querySelectorAll("button, input[type=submit]")]
      .filter((one) => one.checkVisibility()).map(name),
    wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  };
}"""


def wordings():
    """Every wording of the program, from English to German."""
    found = {}
    for path in (ROOT / "backend/crm/german").glob("*.json"):
        found |= json.loads(path.read_text(encoding="utf-8"))
    source = (ROOT / "frontend/apps/dashboard/src/language/german.ts").read_text(encoding="utf-8")
    for english, german in re.findall(
        r'^\s+"((?:[^"\\]|\\.)+)":\s*"((?:[^"\\]|\\.)+)",$', source, re.M
    ):
        found[json.loads(f'"{english}"')] = json.loads(f'"{german}"')
    return {en: de for en, de in found.items() if en != de and "{" not in en and " " in en}


def kind(address):
    return re.sub(r"[0-9a-f-]{36}|\d+", "#", address.split("?")[0].removeprefix(SITE))


@pytest.fixture(scope="module")
def filled(operator):  # noqa: F811
    """One request of a visitor and one call, so that no page is empty."""
    page = operator.home()
    page.goto(f"{FORM}?creative_id=TEST-HR-2&lang=en")
    page.locator("input[name=headcount]").first.fill("120")
    page.locator("form button").first.click()
    for name, value in {
        "company": "Test Office",
        "name": "Test Person",
        "email": "test@example.com",
    }.items():
        page.fill(f"#id_{name}", value)
    for box in page.locator("form input[type=checkbox]").all():
        box.check()
    page.locator("form:has(#id_company) button").click()
    page.wait_for_url(re.compile("/danke/"))
    operator.home()
    page.goto(f"{HOME}voice/")
    page.get_by_role("button", name="Start a simulated call for").click()
    page.wait_for_url("**/talk/")
    return operator


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_page_is_whole_and_in_one_language(filled, browser, language):  # noqa: F811
    page, wrong = filled.page, []
    folder = os.environ.get("EVERY_PAGE_EVIDENCE")
    other = {de: en for en, de in wordings().items()} if language == "en" else wordings()
    page.goto(f"{HOME}?campaign=1")
    page.context.add_cookies([{"name": "lang", "value": language, "url": SITE}])
    elsewhere = "de" if language == "en" else "en"
    waiting, seen, buttons, headers = [HOME, FORM], {}, set(), set()
    while waiting:
        address = waiting.pop(0)
        if seen.get(kind(address), 0) >= OF_EACH_KIND or "/logout" in address:
            continue
        seen[kind(address)] = seen.get(kind(address), 0) + 1
        answer = page.goto(address)
        if "/dashboard/" in page.url:
            page.locator("[data-status]", has_text=re.compile(r"\d\d:\d\d")).wait_for()
        found, where = page.evaluate(READ), kind(address)
        plan = where.endswith("/launch-plan/")  # It names laws and channels.
        if answer is None or answer.status != 200:
            wrong.append(f"{where}: status {answer and answer.status}")
        if "/admin/" in address and not re.fullmatch(ADMIN_PAGES, address.removeprefix(SITE)):
            wrong.append(f"{where}: leads to the raw tables")
        if "/dashboard/" in address and found["wide"] > 0:
            wrong.append(f"{where}: cut off at the side")
        for text, spoken in found["texts"]:
            if not plan and (technical := re.search(TECHNICAL, re.sub(r"https?://\S+", "", text))):
                wrong.append(f"{where}: technical {technical[0]!r} in {text[:80]!r}")
            address_or_name = re.search(r"https?://|SIL Open Font", text)
            foreign = re.search(ONLY[elsewhere], text) and not address_or_name
            if spoken == language and (text in other or foreign):
                wrong.append(f"{where}: {text[:80]!r} is the other language")
        buttons |= {re.sub("( for| für|:) .*", "", name) for name in found["buttons"]}
        if address.startswith(SITE):
            header = page.locator("header .product, .brandbar .product")
            headers.add(" ".join(header.inner_text().split()))
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            name = f"{language}-{len(seen):02}{re.sub('[^a-z]+', '-', where.lower())}"
            page.screenshot(path=f"{folder}/{name}{seen[where]}.png", full_page=True)
        here = [link for link in found["links"] if link.startswith((SITE, FORM))]
        waiting += [link for link in here if "#" not in link and "/export/" not in link]
    assert not wrong, "\n".join(sorted(set(wrong)))
    assert len(seen) >= 14, seen
    small = {"en": "simulation only", "de": "nur Simulation"}[language]
    assert headers == {f"Growth Engine CRM {small}"}
    assert buttons == {pair[language == "de"] for pair in BUTTONS}
    for test in set(BUTTONS.values()):
        assert Path(__file__).with_name(test).exists(), test


def test_the_two_languages_of_the_ads(filled):
    page = filled.page
    page.context.add_cookies([{"name": "lang", "value": "en", "url": SITE}])
    page.goto(f"{HOME}creatives/")
    for button, ads in (("German ads (4)", 4), ("English ads (1)", 1)):
        page.get_by_role("button", name=button).click()
        assert page.locator("main article, main .ads > *").count() >= ads
        assert page.get_by_role("button", name=button).get_attribute("aria-pressed") == "true"
    page.get_by_role("link", name="The microwave is doing overtime again.").first.click()
    page.get_by_role("link", name="Show the German version").click()
    page.get_by_role("heading", name="Die Mikrowelle hat heute wieder Überstunden.").wait_for()
    page.get_by_role("link", name="Show the English version").click()
    page.get_by_role("heading", name="The microwave is doing overtime again.").wait_for()


def test_every_setting_can_be_changed_and_is_kept(filled):
    page = filled.page
    page.context.add_cookies([{"name": "lang", "value": "en", "url": SITE}])

    def form():
        page.goto(f"{HOME}campaign/1/")
        page.get_by_role("button", name="Save", exact=True).wait_for()
        page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true })")

    def values():
        return page.evaluate(
            "[...document.querySelectorAll('main input, main select')]"
            ".map((one) => one.type === 'checkbox' ? one.checked : one.value)"
        )

    form()
    before = values()
    page.get_by_label("Employees at the office, at least").fill("60")
    page.get_by_label("Employees at the office, at most").fill("900")
    page.get_by_label("media").uncheck()
    page.get_by_label("office opening or move").uncheck()
    page.get_by_label("Lowest price per meal").fill("8.10")
    page.get_by_label("German button text").fill("Jetzt vergleichen")
    page.get_by_label("Size of the office").fill("25")
    page.get_by_label("Lunch gap").fill("20")
    changed = values()
    page.get_by_role("button", name="Save", exact=True).click()
    page.wait_for_url(re.compile(r"/dashboard/(\?.*)?$"))
    form()
    assert values() == changed and sum(a != b for a, b in zip(before, changed, strict=True)) == 8
    page.get_by_label("Lunch gap").fill("90")  # The points no longer add up to 100.
    page.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text("add up to 100").wait_for()
    assert page.get_by_label("Lunch gap").input_value() == "90"


@pytest.mark.parametrize("status", [None, 403, 409])
def test_an_erasure_that_failed_says_so(filled, status):
    page = filled.page
    page.context.add_cookies([{"name": "lang", "value": "en", "url": SITE}])
    filled.home()
    filled.follow(page.get_by_role("link", name="Example Birke Beratung GmbH").first)
    page.get_by_text("Contacts on file: 1").click()
    refuse = (
        (lambda route: route.abort())
        if status is None
        else (lambda route: route.fulfill(status=status, json={"error": "Refused for a test."}))
    )
    page.route("**/erase/", refuse)
    page.get_by_role("button", name="Erase this person").click()
    page.get_by_role("button", name="Erase this person").click()
    shown = page.locator("[role=status], [role=alert]").filter(has_text=re.compile(r"\w"))
    shown.filter(has_text=re.compile("Refused|No clear answer")).first.wait_for()
    page.unroute("**/erase/")
    page.get_by_text("Contacts on file: 1").wait_for()


def test_a_person_and_a_request_are_deleted_with_two_clicks(filled):
    filled.page.context.add_cookies([{"name": "lang", "value": "en", "url": SITE}])
    page = filled.home()
    filled.follow(page.get_by_role("link", name="Example Ahorn Software GmbH").first)
    page.get_by_text("Contacts on file: 1").click()
    page.get_by_role("button", name="Erase this person").click()
    page.get_by_role("button", name="Cancel").click()
    assert page.get_by_text("Contacts on file: 1").count() == 1
    page.get_by_role("button", name="Erase this person").click()
    page.get_by_text("The name is deleted for good").wait_for()
    page.get_by_role("button", name="Erase this person").click()
    page.get_by_text("Contacts on file: 0").wait_for()

    page.goto(f"{HOME}inbound/")
    page.get_by_text("Contact and origin").click()
    page.get_by_role("button", name="Delete this request").click()
    page.get_by_role("button", name="Delete this request").click()
    page.get_by_text("No requests yet.").wait_for()
