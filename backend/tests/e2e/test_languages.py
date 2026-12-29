"""English and German in a real browser: what changes with the language and what must not.

It starts "./dev demo" with a database of its own, as the walkthrough does. The dashboard must
be built: pnpm install, then pnpm build.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_languages.py
"""

import json
import re

import pytest

from tests.e2e.test_operator_walkthrough import (  # noqa: F401
    CRM,
    FORM,
    HOME,
    NUREMBERG_HR,
    Operator,
    app,
    browser,
    offline,
    operator,
    voice,
)

pytestmark = pytest.mark.e2e
API = CRM.replace("/admin/", "/api/v1/")
RETURN_TO_THE_TAB = "document.dispatchEvent(new Event('visibilitychange'))"
SECTIONS = ["Übersicht", "Leads", "Ansprache", "Telefonate", "Anzeigen", "Anfragen"]

# Everything a person reads or hears, without what is marked as another language.
# Drafts, ad texts and technical settings on the pages of the CRM tables stay as they were saved.
ORIGINALS = ", ".join(
    f".field-{name}"
    for name in (
        *("body", "content", "files", "settings", "later_settings", "creative", "industries"),
        *("signal_types", "story", "offer_cta", "brief", "texts_to_check", "experiment"),
    )
)
READ = """() => {
  const found = new Set([document.title]);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const at = walker.currentNode.parentElement;
    if (at.closest("script, style, noscript, svg, .language, .form-row.hidden")) continue;
    if (at.closest(ORIGINALS)) continue;
    if (at.closest("[lang]") !== document.documentElement && !at.closest("nav")) continue;
    found.add(walker.currentNode.textContent.trim());
  }
  for (const at of document.querySelectorAll("[aria-label], [data-label], [placeholder]")) {
    for (const name of ["aria-label", "data-label", "placeholder"]) {
      if (at.getAttribute(name)) found.add(at.getAttribute(name));
    }
  }
  return [...found];
}""".replace("ORIGINALS", repr(ORIGINALS))
# Names and records, which stay as they are, and words that are the same in both languages.
SAME = re.compile(
    r"Demo [A-ZÄÖÜ].*(GmbH|AG|KG|SE).*|DEMO-HR-\d.*|(Nürnberg|Bremen)?,? ?(HR|CFO|CEO)?|founder"
    r"|Testweg.*|Testfirma.*|Test Person|test@example\.com|(\w+\.)?example\.com|https://.*"
    r"|Leads( \| .*)?|Leads?:?|Details|Growth Engine|(Name|Status|Version|Region|Format):?|CRM"
    r"|[›#\d ]*demo-\w+( \(simulated\)|, HR, \w+ step \d)?"
    r"|› (Demo|DEMO|Nürnberg, HR).*|Nürnberg, HR(, [-\d]+ [:\d]+ UTC)?"
    r"|sequence-de-1|demo-simulated, DEMO-HR-\d.*"
    r"|[0-9a-f]{16}|[0-9a-f-]{36}|Personalleiterin|Contact 1|Filter|Video|Meta|Simulation"
    r"|\w+ Manager|Procurement|Managing Director"
    r"|LinkedIn.*|Deutsch|English|[\W\d_]*|\w"
)


class Switched:
    def __init__(self, person):
        self.page, self.errors, self.sent = person.page, [], []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("request", self.note)
        self.lists = {
            name: self.page.request.get(f"{API}{name}/").json()
            for name in ("overview", "leads", "outreach", "creatives")
        }

    def note(self, request):
        if request.method != "GET":
            self.sent.append(request.url)

    def open(self, path=""):
        self.page.goto(f"{HOME}{path}")
        self.page.locator("[data-status]").wait_for()

    def choose(self, name):
        with self.page.expect_response(lambda r: "/api/v1/" in r.url):
            self.page.get_by_role("button", name=name, exact=True).click()
        self.page.locator(f"html[lang={name[:2].lower()}]").wait_for()
        # The sections come with the new answer. A page that does not exist has none.
        first = "Übersicht" if name == "Deutsch" else "Overview"
        self.page.wait_for_function(
            "first => [first, undefined].includes(document.querySelector('nav a')?.innerText)",
            arg=first,
        )

    def paths(self):
        run = next(r["id"] for r in self.lists["leads"]["runs"] if r["city"] == "Nürnberg")
        employers = self.page.request.get(f"{API}leads/{run}/").json()["employers"]
        open_ = next(e for e in employers if e["state"] == "incomplete")
        draft = self.lists["outreach"]["sequences"][0]["drafts"][0]["id"]
        ad = self.lists["creatives"]["creatives"][0]["id"]
        return {
            "overview": "",
            "leads": "leads/",
            "run": f"leads/{run}/",
            "ready": f"leads/{run}/{employers[0]['id']}/",
            "incomplete": f"leads/{run}/{open_['id']}/",
            "outreach": "outreach/",
            "draft": f"outreach/{draft}/",
            "voice": "voice/",
            "creatives": "creatives/",
            "creative": f"creatives/{ad}/",
            "inbound": "inbound/",
            "missing": "leads/00000000-0000-4000-8000-000000000000/",
        }


@pytest.fixture
def switched(operator, browser):  # noqa: F811
    person = Operator(browser)
    person.home()
    shown = Switched(person)
    yield shown
    assert shown.errors == [] and person.outside == []
    person.page.context.close()


def read(page):
    page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true })")
    return set(page.evaluate(READ))


def untranslated(english, german):
    return sorted(text for text in english & german if not SAME.fullmatch(text))


@pytest.mark.parametrize("width", [390, 1360])
def test_no_page_mixes_the_languages(switched, width):
    page = switched.page
    page.set_viewport_size({"width": width, "height": 900})
    too_wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    left = {}
    for name, path in switched.paths().items():
        page.goto(f"{HOME}{path}")
        page.locator("h1").wait_for()
        english = read(page)
        switched.choose("Deutsch")
        if found := untranslated(english, read(page)):
            left[name] = found
        assert page.evaluate(too_wide) == 0, name
        switched.choose("English")
        again = {text for text in read(page) if not re.search(r"\d\d:\d\d", text)}
        assert again <= english, name
    assert left == {}, left
    assert switched.sent == []


@pytest.mark.parametrize(
    "table",
    [
        *("", "crm/campaignrun/", "crm/scoreresult/", "crm/company/", "crm/campaign/"),
        *("outreach/draft/", "outreach/voicecall/", "creative/creativeversion/"),
        *("creative/performanceresult/", "inbound/lead/", "inbound/followuptask/"),
    ],
)
def test_no_crm_table_mixes_the_languages(switched, table):
    page = switched.page
    left = {}
    for place in ("list", "record"):
        page.goto(CRM + table)
        if place == "record":
            first = page.locator("#result_list tbody th a").first
            if table == "" or not first.count():
                continue
            page.goto(CRM.replace("/admin/", "") + first.get_attribute("href"))
        address = page.url
        english = read(page)
        page.locator(".language a", has_text="Deutsch").click()
        page.locator("html[lang=de]").wait_for()
        assert page.url == address
        assert page.locator(".worknav a").all_inner_texts() == SECTIONS
        if found := untranslated(english, read(page)):
            left[place] = found
        page.locator(".language a", has_text="English").click()
        page.locator("html[lang^=en]").wait_for()
    assert left == {}, left
    assert switched.sent == []


def test_the_same_draft_stays_open_and_its_text_stays_german(switched):
    page, path = switched.page, switched.paths()["draft"]
    switched.open(path)
    before = page.locator(".letter").inner_text(), page.locator("h1").inner_text(), page.url
    switched.choose("Deutsch")
    assert page.locator("nav a").all_inner_texts() == SECTIONS
    assert page.locator("nav a[aria-current]").inner_text() == "Ansprache"
    assert (page.locator(".letter").inner_text(), page.url) == (before[0], before[2])
    assert before[1].split(" to ")[1] == page.locator("h1").inner_text().split(" an ")[1]
    assert page.locator("[data-review]").inner_text() == "Zu prüfen"
    assert "Sprache des Entwurfs: Deutsch" in page.locator("main").inner_text()
    page.reload()
    page.get_by_text("Geprüft um").wait_for()  # The choice is kept.
    switched.choose("English")
    assert page.locator("h1").inner_text() == before[1] and switched.sent == []


def test_details_and_a_ticked_box_survive_the_switch_without_a_release(switched):
    page = switched.page
    switched.open(switched.paths()["creative"])
    page.get_by_text("Brief", exact=True).click()
    page.get_by_role("checkbox").check()
    switched.choose("Deutsch")
    assert page.get_by_role("checkbox").is_checked()
    assert page.locator("details[open] summary").all_inner_texts() == ["Briefing"]
    assert "Sprache der Anzeige: Deutsch" in page.locator("main").inner_text()
    assert page.get_by_role("button", name="Diese Anzeige freigeben").is_enabled()
    assert switched.sent == []


def test_a_german_operator_approves_one_draft_and_releases_one_ad(switched):
    page, paths = switched.page, switched.paths()
    switched.open()
    switched.choose("Deutsch")
    switched.open(paths["draft"])
    page.get_by_role("button", name="Diesen Text freigeben").click()
    page.get_by_text("Freigegeben. Es wurde nichts gesendet.").wait_for()
    page.reload()
    page.get_by_text("Geprüft um").wait_for()
    assert page.locator("[data-review]").inner_text() == "Freigegeben (nicht gesendet)"
    switched.open(paths["creative"])
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Diese Anzeige freigeben").click()
    page.get_by_text("Freigegeben von founder").or_(page.locator("[data-review]")).first.wait_for()
    switched.open("creatives/")
    assert page.locator("[data-released=true]").count() == 1
    assert len(switched.sent) == 2


def test_a_german_operator_sees_why_an_employer_is_ready_or_not(switched):
    page, paths = switched.page, switched.paths()
    switched.open()
    switched.choose("Deutsch")
    switched.open(paths["ready"])
    assert page.locator(".verdict").all_inner_texts() == ["Fertig recherchiert", "Nein"]
    assert page.locator("h1").inner_text() in NUREMBERG_HR
    switched.open(paths["incomplete"])
    assert page.locator(".verdict").all_inner_texts() == ["Angaben fehlen", "Nein"]


def test_the_call_starts_in_the_language_of_the_page_unless_another_is_chosen(switched):
    page = switched.page
    switched.open("voice/")
    switched.choose("Deutsch")
    page.get_by_role("button", name="Simuliertes Gespräch").click()
    page.wait_for_url("**/talk/")
    assert "Gesprochene Sprache: Deutsch" in page.locator("body").inner_text()
    spoken = page.locator("main, body").first.inner_text()
    address, sent = page.url, len(switched.sent)
    page.locator("[data-in-place] a", has_text="English").click()
    assert page.locator(".worknav a").first.inner_text() == "Overview"
    assert page.url == address and page.locator("html").get_attribute("lang") == "de"
    assert "Gesprochene Sprache: Deutsch" in spoken and len(switched.sent) == sent
    switched.open("voice/")
    assert "Spoken: German" in page.locator("tbody tr").first.inner_text()


def test_the_english_launch_plan_says_so_on_a_german_page(switched):
    page = switched.page
    switched.open()
    switched.choose("Deutsch")
    page.get_by_role("link", name="Startplan").click()
    page.get_by_text("Dieses Dokument gibt es nur auf Englisch.").wait_for()
    assert page.locator(".worknav a").all_inner_texts() == SECTIONS
    page.locator(".language a", has_text="English").click()
    page.locator(".worknav a", has_text="Overview").wait_for()
    assert "Dokument" not in page.locator(".workbar").inner_text()


def test_the_calculator_opens_in_the_language_of_the_dashboard(switched):
    page = switched.page
    for name, wording in (("Deutsch", "Rechner öffnen"), ("English", "Open the calculator page")):
        switched.open("inbound/")
        if page.locator("html").get_attribute("lang") != name[:2].lower():
            switched.choose(name)
        page.get_by_role("link", name=wording).click()
        page.wait_for_url(f"{FORM}**")
        assert page.locator("html").get_attribute("lang") == name[:2].lower()


def test_a_half_filled_calculator_keeps_everything_and_asks_once(switched, browser):  # noqa: F811
    page = browser.new_context().new_page()
    page.set_default_timeout(5_000)
    page.goto(f"{FORM}?creative_id=DEMO-HR-3")
    assert page.locator("html").get_attribute("lang") == "de"  # A first visit.
    page.get_by_label("Mitarbeitende am Standort").first.fill("1.000")
    page.get_by_role("button", name="Kosten fürs Team vergleichen").click()
    page.locator("#ergebnis table").wait_for()
    german = page.locator("#ergebnis td strong").all_inner_texts()
    key = page.locator("[name=submission_key]").input_value()
    page.fill("#id_company", "Testfirma Sprachen")
    page.fill("#id_name", "Test Person")
    page.locator(".language a", has_text="English").click()
    page.locator("html[lang=en]").wait_for()
    english = page.locator("#ergebnis td strong").all_inner_texts()
    digits = [re.sub(r"\D", "", amount) for amount in german]
    assert len(german) == 3 and [re.sub(r"\D", "", amount) for amount in english] == digits
    assert english != german
    assert page.locator("#id_company").input_value() == "Testfirma Sprachen"
    assert page.locator("#id_name").input_value() == "Test Person"
    assert page.locator("[name=submission_key]").input_value() == key
    assert switched.page.request.get(f"{API}inbound/").json()["requests"] == []
    page.fill("#id_email", "test@example.com")
    page.get_by_role("button", name="Save the request").dblclick()
    page.wait_for_url(re.compile("/danke/"))
    assert page.locator("html").get_attribute("lang") == "en"
    [saved] = switched.page.request.get(f"{API}inbound/").json()["requests"]
    assert (saved["company"], saved["headcount"]) == ("Testfirma Sprachen", 1000)
    assert saved["creative_id"] == "DEMO-HR-3" and saved["task"]["status"] == "open"
    page.context.close()
    switched.open("inbound/")
    switched.choose("Deutsch")
    row = switched.page.locator("tbody tr")
    assert row.count() == 1 and row.locator("[data-task]").inner_text() == "Offen"
    assert "Anfrage prüfen" in row.inner_text() and "1.000" in row.inner_text()


def test_loading_and_failing_speak_german_too(switched):
    page = switched.page
    switched.open("leads/")
    switched.choose("Deutsch")
    waiting = []
    page.route(f"{API}leads/", waiting.append)
    page.reload()
    page.get_by_text("Wird geladen").wait_for()
    waiting[0].abort()
    page.get_by_text("Diese Seite konnte nicht geladen werden").wait_for()
    assert page.get_by_role("button", name="Erneut versuchen").count() == 1
    page.unroute(f"{API}leads/")
    empty = json.dumps({**switched.lists["leads"], "runs": [], "total": 0})
    page.route(f"{API}leads/", lambda route: route.fulfill(body=empty))
    page.get_by_role("button", name="Erneut versuchen").click()
    page.get_by_text("Noch kein Lauf gespeichert").wait_for()


def test_another_tab_follows_the_choice(switched):
    switched.open("leads/")
    other = switched.page.context.new_page()
    other.goto(HOME)
    other.get_by_role("button", name="Deutsch", exact=True).click()
    switched.page.evaluate(RETURN_TO_THE_TAB)
    switched.page.get_by_role("heading", name="Gespeicherte Läufe").wait_for()


def test_the_language_changes_nothing_while_city_and_persona_change(switched, operator):  # noqa: F811
    page = switched.page
    first = operator.home() and operator.overview()
    operator.change_campaign(persona="CFO")
    operator.refresh()
    cfo = operator.overview()
    switched.open()
    switched.choose("Deutsch")
    now = page.request.get(f"{API}overview/").json()["campaigns"][0]
    assert now["persona"] == "CFO" and cfo["run"] in now["links"]["run"]
    assert page.locator("h1").inner_text() == "Nürnberg, CFO"
    operator.change_campaign(persona="HR")
    assert operator.overview() == first
    operator.change_campaign(city="Bremen")
    operator.refresh()
    assert operator.overview()["title"] == "Bremen, HR"
    switched.open(switched.paths()["run"])
    assert page.locator("h1").inner_text() == "Nürnberg, HR"  # The first run, unchanged.
    runs = page.request.get(f"{API}leads/").json()["runs"]
    switched.choose("English")
    assert page.request.get(f"{API}leads/").json()["runs"] == runs
    assert switched.sent == []


def test_unsent_entries_do_not_reach_the_next_person(switched):
    page = switched.page
    page.goto(f"{CRM}crm/campaign/add/")
    page.fill("#id_city", "Hamburg")
    page.locator(".language a", has_text="Deutsch").click()
    page.locator("html[lang=de]").wait_for()
    assert page.locator("#id_city").input_value() == "Hamburg"
    page.fill("#id_city", "Kiel")
    page.context.clear_cookies(name="sessionid")  # The session ends before the switch.
    page.locator(".language a", has_text="English").click()
    page.wait_for_url("**/admin/login/**")
    assert page.evaluate("sessionStorage.length") == 0
    page.locator(".language a", has_text="Deutsch").click()  # The login page has the choice too.
    page.get_by_role("button", name="Anmelden").wait_for()


def test_ticked_rows_are_not_ticked_again_on_other_records(switched):
    page = switched.page
    page.goto(f"{CRM}crm/company/")
    page.locator("#result_list tbody input[type=checkbox]").first.check()
    page.locator(".language a", has_text="Deutsch").click()
    page.locator("html[lang=de]").wait_for()
    assert page.locator("#result_list input:checked").count() == 0


def test_dates_and_added_rows_of_a_crm_form_survive_and_can_be_saved(switched):
    page = switched.page
    page.goto(f"{CRM}crm/company/")
    page.locator("#result_list tbody th a").first.click()
    page.locator(".add-row a").click()
    rows = page.locator("[name=contacts-TOTAL_FORMS]").input_value()
    new = f"[name=contacts-{int(rows) - 1}-"
    page.fill(f"{new}name]", "Test Person")
    page.fill(f"{new}role]", "Office Manager")
    page.fill(f"{new}source_url]", "https://example.com/team")
    page.fill(f"{new}checked_on]", "27/12/2026")
    for language, day in (("Deutsch", "27.12.2026"), ("English", "27/12/2026")):
        page.locator(".language a", has_text=language).click()
        page.locator(f"html[lang^={language[:2].lower()}]").wait_for()
        page.wait_for_load_state("load")
        assert page.locator("[name=contacts-TOTAL_FORMS]").input_value() == rows
        assert page.locator(f"{new}name]").input_value() == "Test Person"
        assert page.locator(f"{new}checked_on]").input_value() == day
    page.locator(".language a", has_text="Deutsch").click()
    page.locator("html[lang=de]").wait_for()
    page.wait_for_load_state("load")
    page.locator("[name=_continue]").click()
    page.locator(".messagelist .success").wait_for()
    assert page.locator(f"{new}checked_on]").input_value() == "27.12.2026"


def test_the_login_page_shows_which_language_is_chosen(switched):
    page = switched.page
    page.context.clear_cookies(name="sessionid")
    page.goto(CRM)
    for language in ("English", "Deutsch"):
        page.locator(".language a", has_text=language).click()
        chosen = page.locator(".language a[aria-current]", has_text=language)
        chosen.wait_for()
        assert chosen.evaluate("item => getComputedStyle(item).fontWeight") == "700"
