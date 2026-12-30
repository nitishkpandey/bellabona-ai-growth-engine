"""What a founder does: start the app, use all four engines and change persona and city.

It starts "./dev" with a new data folder of its own, so ports 8000 and 8001 must be free. All
employers are invented and come from tests/examples.py. The spoken call uses scripted stand-ins for
the speech tools and the language model; tests/live covers the real ones. Set
WALKTHROUGH_EVIDENCE to a folder to keep pictures and a log.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_operator_walkthrough.py
"""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[3]
CRM, FORM = "http://127.0.0.1:8000/admin/", "http://127.0.0.1:8001/"
HOME = CRM.replace("/admin/", "/dashboard/")
LOGIN = {"username": "founder", "password": "only-for-this-test"}
NUREMBERG = {
    "Example Ahorn Software GmbH",
    "Example Birke Beratung GmbH",
    "Example Celesta Medien GmbH",
}
SAID = {
    "Rund neunzig.": {"intents": ["answer"], "attendance": 90},
    "Wir bestellen beim Lieferdienst.": {"intents": ["answer"], "lunch": "delivery"},
    "Ja, dafür bin ich zuständig.": {"intents": ["answer"], "decides": "yes"},
    "Ja, genau dieser Termin passt.": {"intents": ["confirm"]},
}
SAID_IN_ENGLISH = {
    "We have ninety employees.": {"intents": ["answer"], "attendance": 90},
    "We already use a delivery service.": {"intents": ["answer"], "lunch": "delivery"},
    "Yes, I am responsible for that.": {"intents": ["answer"], "decides": "yes"},
    "Yes, that time works for me.": {"intents": ["confirm"]},
}
SPEECH = """#!{python}
import json, sys, wave
said = iter({said})
print(json.dumps({{"ready": True}}), flush=True)
for line in sys.stdin:
    request, answer = json.loads(line), {{}}
    if request["do"] == "hear":
        answer = {{"text": next(said)}}
    else:
        with wave.open(request["path"], "wb") as file:
            file.setparams((1, 2, 16000, 0, "NONE", "none"))
            file.writeframes(bytes(3200))
    print(json.dumps(answer), flush=True)
"""


@pytest.fixture(autouse=True)
def offline():
    """The browser needs this computer's own address. Other requests are refused in `page`."""


MODEL = json.loads((ROOT / "campaigns/campaign.json").read_text(encoding="utf-8"))["ai"]["model"]


def number(pattern, text):
    found = re.search(pattern, text)
    assert found, pattern
    return int(found[1])


class Model(BaseHTTPRequestHandler):
    """Stands in for the local language model and knows the sentences above."""

    def _send(self, content):
        body = json.dumps(content).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send({"models": [{"name": MODEL}]})

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        said = re.split(" (?:Antwort|Answer): ", asked["messages"][-1]["content"], maxsplit=1)[1]
        meant = {**SAID, **SAID_IN_ENGLISH}[said]
        answer = {"attendance": None, "lunch": None, "decides": None, **meant}
        self._send({"message": {"content": json.dumps(answer)}})

    def log_message(self, format, *args):
        """Quiet."""


@pytest.fixture(scope="module")
def voice(tmp_path_factory):
    home = tmp_path_factory.mktemp("voice")
    (home / ".venv/bin").mkdir(parents=True)
    (home / "models").mkdir()
    for name in ("ggml-small.bin", "thorsten.onnx"):
        (home / "models" / name).touch()
    python = home / ".venv/bin/python"
    said = [*SAID, *SAID_IN_ENGLISH]  # In the order of the two calls.
    python.write_text(SPEECH.format(python=sys.executable, said=said), encoding="utf-8")
    python.chmod(0o700)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield {"VOICE_HOME": str(home), "VOICE_MODEL_URL": f"http://127.0.0.1:{server.server_port}"}
    server.shutdown()


class App:
    """The app as a person starts it. Every start uses the same data folder."""

    def __init__(self, folder, examples=True):
        self.process = None
        self.env = {**os.environ, "BACKEND_VAR": str(folder), "PYTHONUNBUFFERED": "1"}
        self.env.pop("BACKEND_DB", None)
        # Five ads that are drawn already. The app would draw its own 60 at the first start.
        self._manage("migrate", "-v0")
        self._manage("import_campaign")
        for brief, batch in {"ads.json": "launch-2", "ads.en.json": "launch-2-en"}.items():
            self._manage("make_creatives", f"tests/data/{brief}", "--output", batch)
        self._manage("fill_empty_database")
        if examples:  # The app has none of its own.
            self._manage("shell", "-v0", "-c", "from tests.examples import load; load()")

    def _manage(self, *words):
        command = [sys.executable, "manage.py", *words]
        subprocess.run(command, cwd=ROOT / "backend", env=self.env, check=True)  # noqa: S603

    def start(self, **extra):
        env = {**self.env, **extra}
        env |= {f"DJANGO_SUPERUSER_{name.upper()}": value for name, value in LOGIN.items()}
        env["DJANGO_SUPERUSER_EMAIL"] = "founder@example.com"
        command = os.environ.get("WALKTHROUGH_COMMAND", "./dev").split()
        self.process = subprocess.Popen(  # noqa: S603 - fixed program, no shell
            command, cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True, start_new_session=True
        )
        lines = []
        for line in self.process.stdout or ():
            lines.append(line)
            if "Ctrl+C" in line:
                return
        raise AssertionError("".join(lines))

    def press_ctrl_c(self):
        if self.process and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGINT)
            self.process.wait(timeout=20)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    app = App(tmp_path_factory.mktemp("app"))
    yield app
    app.press_ctrl_c()


def is_open(port):
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture(scope="module")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as tool:
        flags = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]
        browser = tool.chromium.launch(channel="chrome", args=flags)
        yield browser
        browser.close()


class Operator:
    """One signed-in person with a browser, who notes what they see."""

    def __init__(self, browser):
        self.page = browser.new_context(viewport={"width": 1360, "height": 1000}).new_page()
        self.page.set_default_timeout(5_000)
        self.page.route("**/*", self._only_here)
        self.outside = []
        self.folder = os.environ.get("WALKTHROUGH_EVIDENCE")

    def _only_here(self, route):
        if route.request.url.startswith(("http://127.0.0.1:800", "blob:", "data:")):
            return route.continue_()
        self.outside.append(route.request.url)
        return route.abort()

    def note(self, name, seen):
        if self.folder:
            folder = Path(self.folder)
            folder.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=folder / f"{name}.png", full_page=True)
            with (folder / "log.jsonl").open("a", encoding="utf-8") as log:
                entry = {"step": name, "url": self.page.url, "seen": seen}
                log.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def text(self):
        return self.page.locator("body").inner_text()

    def follow(self, target):
        """Click and wait for the next page."""
        with self.page.expect_navigation():
            target.click()

    def home(self):
        self.page.goto(HOME)
        if self.page.locator("#id_username").count():
            self.page.fill("#id_username", LOGIN["username"])
            self.page.fill("#id_password", LOGIN["password"])
            self.follow(self.page.locator("[type=submit]"))
        self.page.locator("[data-status]", has_text="hecked at").first.wait_for()
        return self.page

    def change_campaign(self, **values):
        self.home().get_by_role("link", name="Change city or persona").click()
        for name, value in values.items():
            field = self.page.locator(f"select[name={name}]")
            field.wait_for()
            if value in field.locator("option").all_inner_texts():
                field.select_option(value)
            else:
                field.select_option("")
                self.page.get_by_label("Name of the city").fill(value)
        self.follow(self.page.get_by_role("button", name="Save", exact=True))
        self.home()

    def refresh(self):
        self.page.get_by_role("button", name=re.compile("^Rank and draft")).click()
        self.page.wait_for_selector(".messages")
        self.page.locator("[data-status]", has_text="hecked at").wait_for()

    def overview(self):
        """City, persona, run, employers and drafts, read from the page."""
        text = self.text()
        opens = self.page.get_by_role("link", name="Open this saved run")
        address = opens.get_attribute("href") if opens.count() else None
        run = re.findall("[0-9a-f-]{36}", address)[0] if address else None
        self.compare_with_the_api(run)
        return {
            "title": self.page.locator("h1").inner_text(),
            "run": run,
            "companies": number(r"(\d+)\s+employers researched", text) if run else None,
            "drafts": number(r"(\d+)\s+drafts on file for", text) if run else None,
            "ready": self.page.locator("[data-state=ready] th a").all_inner_texts(),
        }

    def compare_with_the_api(self, run):
        """The panel has asked the endpoint, and both show the same run and numbers."""
        self.page.locator("[data-status]", has_text="hecked at").wait_for()
        answer = self.page.request.get(CRM.replace("/admin/", "/api/v1/overview/")).json()
        (campaign,) = answer["campaigns"]
        assert campaign["run_id"] == run
        assert campaign["state"] == ("completed" if run else "no_saved_run")
        for name in ("companies", "ready", "drafts", "qualified"):
            shown = self.page.locator(f"[data-count={name}] b")
            assert (int(shown.inner_text()) if shown.count() else None) == campaign[name]

    def drafts(self):
        """Who the listed drafts are for: company, city and persona of every sequence."""
        self.home()
        self.follow(self.page.get_by_role("link", name="drafts on file for "))
        self.page.locator("[data-status]").wait_for()
        return [
            (
                re.sub(r"^\d+\. ", "", row.locator("h2").inner_text()),  # Without the place.
                *(row.locator("p").first.text_content() or "").split(".")[0].split(", "),
            )
            for row in self.page.locator(".sequence").all()
        ]


@pytest.fixture(scope="module")
def operator(app, voice, browser):
    app.start(**voice)
    return Operator(browser)


def test_the_overview_leads_to_all_engines_and_the_launch_plan(operator):
    page = operator.home()
    assert page.url == HOME
    for name in ("Launch plan", "Leads", "Outreach drafts", "Voice"):
        assert page.get_by_role("link", name=name, exact=True).count() == 1
    for name in ("Ads", "Lunch calculator requests", "Open the calculator page"):
        assert page.get_by_role("main").get_by_role("link", name=name, exact=True).count() == 1
    operator.note("01-overview", operator.overview())
    operator.follow(page.get_by_role("link", name="Launch plan", exact=True))
    assert "Nuremberg" in page.title() and "Growth Plan" in page.title()
    operator.note("02-launch-plan", page.title())


def test_the_navigation_reaches_every_engine_and_a_saved_run(operator):
    page = operator.home()
    names = ["Overview", "Leads", "Outreach", "Voice", "Creatives", "Inbound"]
    for name in [*names[1:], "Overview"]:
        links = page.get_by_role("navigation", name="Growth Engine").get_by_role("link")
        assert links.all_inner_texts() == names
        operator.follow(links.filter(has_text=name))
        page.locator("nav [aria-current=page]").wait_for()
        assert page.locator("nav [aria-current=page]").all_inner_texts() == [name]
    seen = operator.overview()
    operator.follow(page.get_by_role("link", name="Leads", exact=True))
    row = page.get_by_role("row").nth(1)
    assert "Nürnberg, HR" in row.inner_text() and "Invented" in row.inner_text()
    assert row.get_by_role("cell").nth(1).inner_text() == str(seen["companies"])
    operator.follow(row.get_by_role("link", name="Nürnberg, HR"))
    page.locator("[data-status]").wait_for()
    assert seen["run"] in page.url and page.locator("h1").inner_text() == "Nürnberg, HR"
    assert page.locator("tbody tr").count() == seen["companies"]
    operator.note("02b-saved-run", "opened from the navigation")


def test_leads_show_why_an_employer_is_ready_or_not(operator):
    page = operator.home()
    assert set(operator.overview()["ready"]) == NUREMBERG
    operator.follow(page.get_by_role("link", name="Example Ahorn Software GmbH").first)
    page.locator("[data-status]").wait_for()
    seen = operator.text()
    for part in ("Nürnberg, HR", "Research-ready", "Testweg 1"):
        assert part in seen
    page.get_by_text("How the place was estimated").click()
    assert "contact for the persona" in page.locator("[data-answer=yes]").inner_text()
    assert page.locator("a[href='https://example.com/example-ahorn/site_staff']").count() == 1
    assert "reported" in seen and "Staff at this site is unknown" in seen
    operator.note("03-ranked-employer", "ready, with sources and official reasons")
    assert page.locator(".verdict").all_inner_texts() == ["Research-ready", "No"]
    operator.follow(page.get_by_role("link", name="Back to Nürnberg, HR"))
    operator.follow(page.locator("table").get_by_role("link", name="Example Distel Finanz AG"))
    page.locator("[data-status]").wait_for()
    seen = operator.text()
    assert page.locator(".verdict").all_inner_texts() == ["Facts missing", "No"]
    assert "site headcount" in page.locator("section[data-state] ul").nth(1).inner_text()
    operator.note("04-incomplete-employer", "incomplete, site headcount missing")


def test_an_approval_survives_a_reload_and_nothing_is_sent(operator):
    page = operator.home()
    operator.follow(page.get_by_role("link", name="Example Ahorn Software GmbH").first)
    operator.follow(page.get_by_role("link", name="Open the drafts for HR (6)"))
    page.locator("[data-status]").wait_for()
    assert page.locator(".drafts li").count() == 6
    operator.follow(page.locator(".drafts a").first)
    page.get_by_role("button", name="Approve this text").click()
    page.get_by_text("Approved. Nothing was sent.").wait_for()
    page.reload()
    page.locator("[data-status]").wait_for()
    assert page.locator("[data-review]").inner_text() == "Approved (not sent)"
    assert f"by {LOGIN['username']}" in operator.text()
    assert page.locator(".drafts b", has_text="Needs review").count() == 5
    operator.note("05-approved-draft", "Approved, by founder, after a reload")


@pytest.mark.parametrize(
    ("language", "said", "every_call", "deleted"),
    [
        ("Deutsch", SAID, "Alle Gespräche ansehen", "Aufnahme gelöscht"),
        ("English", SAID_IN_ENGLISH, "See all calls", "recording is deleted"),
    ],
)
def test_a_simulated_call_ends_in_the_crm(operator, language, said, every_call, deleted):
    page = operator.home()
    operator.follow(page.get_by_role("link", name="Voice", exact=True))
    page.get_by_label(language, exact=True).check()
    operator.follow(page.get_by_role("button", name="Start a simulated call for Nürnberg, HR"))
    page.click("#begin")
    page.click("#agree")
    for number in range(1, len(said) + 1):
        page.wait_for_selector("#done:enabled")
        page.click("#done")
        page.wait_for_function(f"document.querySelectorAll('li.prospect').length === {number}")
    page.wait_for_selector("#result:visible")
    assert page.locator("#missing").is_hidden()
    operator.note(f"06-simulated-call-{language}", page.locator("main, body").first.inner_text())
    operator.follow(page.get_by_role("link", name=every_call))
    page.locator("[data-status]").wait_for()
    assert page.url == f"{HOME}voice/"
    newest = page.locator("tbody tr").first
    newest.get_by_text("Read the summary").click()
    seen = newest.inner_text()
    assert "about 90" in seen and "Lunch today: delivery" in seen
    assert "SIMULATION with an invented prospect" in seen
    assert "Simulated booking" in seen and "(invented company)" in seen
    assert {"Deutsch": "Spoken: German", "English": "Spoken: English"}[language] in seen
    operator.note(f"07-call-outcome-{language}", "Simulated booking, about 90 people")
    page.go_back()
    page.reload()
    page.click("#delete")
    page.wait_for_selector(f"text={deleted}")


def test_an_ad_shows_its_own_recommendation(operator):
    page = operator.home()
    operator.follow(page.get_by_role("main").get_by_role("link", name="Ads", exact=True))
    page.get_by_role("button", name="English ads (1)").wait_for()
    assert page.locator(".ads li").count() == 1  # The page is in English.
    operator.follow(page.locator(".ads a"))
    page.locator("[data-status]").wait_for()
    assert "Creative language: English" in operator.text()
    page.go_back()
    page.get_by_role("button", name="German ads (4)").click()
    assert page.locator(".ads li").count() == 4
    operator.follow(page.get_by_role("link", name="Der Obstkorb steht schon"))
    page.locator("[data-status]").wait_for()
    drawn = page.locator(".drawn img")
    assert drawn.evaluate("image => image.decode().then(() => image.naturalWidth)") == 1080
    seen = operator.text()
    assert "HR, Picture on Meta" in seen and "Needs review" in seen
    assert "Der Obstkorb steht schon in jeder Stellenanzeige." in seen
    assert "SIMULATED" in seen and "the comparison" not in seen
    page.get_by_text("Results and recommendation for TEST-HR-2").click()
    result = page.locator(".result").inner_text()
    assert "SIMULATED" in result and "the comparison" in result
    assert not re.search("TEST-HR-[134]", seen)
    operator.note("08-ad", result)
    release = page.get_by_role("button", name="Release this ad")
    assert release.is_disabled()
    page.get_by_label("I read every text of TEST-HR-2").check()
    release.click()
    page.get_by_text("Released by founder").wait_for()
    operator.follow(page.get_by_role("link", name="All creatives"))
    page.get_by_role("button", name="German ads (4)").click()
    ads = page.locator(".ads li")
    assert "Released by founder" in ads.filter(has_text="TEST-HR-2").inner_text()
    assert ads.filter(has_text="Needs review").count() == 3
    operator.note("09-released-ad", "only TEST-HR-2 is released")


def test_a_calculator_request_reaches_the_crm(operator):
    page = operator.home()
    operator.follow(page.get_by_role("link", name="Open the calculator page"))
    page.goto(f"{FORM}?creative_id=TEST-HR-2")
    page.get_by_label("Mitarbeitende am Standort").first.fill("120")
    operator.follow(page.get_by_role("button", name="Kosten fürs Team vergleichen"))
    operator.note("10-calculator", page.locator("#ergebnis").inner_text())
    result = page.url
    page.goto(page.get_by_role("link", name="Bericht zum Drucken öffnen").evaluate("a => a.href"))
    assert "120" in operator.text()
    operator.note("11-report", page.title())
    page.goto(result)
    for name, value in {
        "company": "Testfirma Walkthrough",
        "name": "Test Person",
        "email": "test@example.com",
    }.items():
        page.fill(f"#id_{name}", value)
    for box in page.locator("form input[type=checkbox]").all():
        box.check()
    operator.follow(page.get_by_role("button", name="Anfrage speichern"))
    page.wait_for_url(re.compile("/danke/"))
    operator.note("12-thanks", operator.text())
    operator.follow(operator.home().get_by_role("link", name="Lunch calculator requests"))
    page.locator("[data-status]").wait_for()
    row = page.locator("tbody tr", has_text="Testfirma Walkthrough")
    row.get_by_text("Contact and origin").click()
    assert "TEST-HR-2" in row.inner_text() and "120" in row.inner_text()
    operator.note("13-request", row.inner_text())
    assert row.count() == 1 and row.locator("[data-task]").inner_text() == "Open"
    row.get_by_role("button", name="Mark as done").click()
    row.locator("[data-task=done]").wait_for()
    page.reload()
    row = page.locator("tbody tr", has_text="Testfirma Walkthrough")
    row.locator("[data-task=done]").wait_for()
    operator.note("14-follow-up", row.inner_text())


def test_a_changed_persona_or_city_changes_everything_and_keeps_history(operator):
    operator.home()
    first = operator.overview()
    assert (first["title"], first["companies"], first["drafts"]) == ("Nürnberg, HR", 5, 18)
    before = operator.drafts()
    assert {row[0] for row in before} == NUREMBERG
    assert {row[1:] for row in before} == {("Nürnberg", "HR")}

    operator.change_campaign(persona="CFO")
    stale = operator.overview()
    assert (stale["title"], stale["run"], stale["drafts"]) == ("Nürnberg, CFO", None, None)
    operator.refresh()
    cfo = operator.overview()
    assert cfo["run"] != first["run"] and (cfo["companies"], cfo["drafts"]) == (5, 18)
    operator.note("15-switched-to-cfo", cfo)
    assert set(operator.drafts()) == {(name, "Nürnberg", "CFO") for name in NUREMBERG}

    operator.change_campaign(persona="HR")
    restored = operator.overview()
    assert restored == first  # The saved run, without new work.

    operator.change_campaign(city="Bremen")
    assert operator.overview()["run"] is None
    operator.refresh()
    bremen = operator.overview()
    assert (bremen["title"], bremen["companies"], bremen["drafts"]) == ("Bremen, HR", 3, 6)
    operator.note("16-switched-to-bremen", bremen)
    assert set(operator.drafts()) == {("Example Fichte Logistik GmbH", "Bremen", "HR")}

    operator.follow(operator.home().get_by_role("link", name="Leads", exact=True))
    operator.page.locator("[data-status]").wait_for()
    listed = operator.page.locator("tbody th a").all_inner_texts()
    assert listed == ["Bremen, HR", "Nürnberg, CFO", "Nürnberg, HR"]
    operator.follow(operator.page.get_by_role("link", name="Nürnberg, HR"))
    operator.page.locator("[data-status]").wait_for()
    assert first["run"] in operator.page.url and "18 drafts for this run" in operator.text()
    operator.page.get_by_text("Settings of this run").click()
    seen = operator.text()
    settings = operator.page.locator("details .brief").inner_text().split("\n")
    assert "5 employers" in seen and {"Nürnberg", "HR"} <= set(settings)
    operator.note("17-original-run", f"{first['run']}: Nürnberg, HR, 5 employers, 18 drafts")

    operator.change_campaign(city="Hamburg")  # Nothing is on file there.
    operator.refresh()
    nothing = operator.overview()
    assert (nothing["title"], nothing["companies"], nothing["drafts"]) == ("Hamburg, HR", 0, 0)
    assert "No data source covers Hamburg" in operator.text()
    operator.note("18-city-without-research", nothing)
    operator.change_campaign(city="Nürnberg")
    assert operator.overview() == first
    assert operator.outside == []


def test_a_restart_keeps_everything_and_explains_a_missing_voice(app, operator, tmp_path):
    operator.home()
    before = operator.overview()
    app.press_ctrl_c()
    assert not is_open(8000) and not is_open(8001)
    app.start(VOICE_HOME=str(tmp_path), VOICE_MODEL_URL="http://127.0.0.1:9")
    page = operator.home()
    assert operator.overview() == before
    operator.follow(page.get_by_role("link", name="Lunch calculator requests"))
    page.locator("[data-status]").wait_for()
    assert "Testfirma Walkthrough" in operator.text()
    operator.follow(operator.home().get_by_role("link", name="Voice", exact=True))
    page.get_by_role("radio", name="Deutsch").check()
    operator.follow(page.get_by_role("button", name="Start a simulated call for Nürnberg, HR"))
    page.wait_for_selector("#missing:visible")
    assert "Sprechen ist gerade nicht möglich" in page.locator("#missing").inner_text()
    operator.note("19-voice-unavailable", page.locator("#missing").inner_text())
    page.click("#begin")
    page.click("#disagree")
    page.wait_for_selector("text=Es wird nichts aufgezeichnet.")
