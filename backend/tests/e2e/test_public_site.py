"""The production start script behind HTTPS, in a real browser. Uses a throwaway database.

uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_public_site.py
"""

import os
import re
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request

import pytest
from django.conf import settings

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def offline():
    """The browser needs this computer's own address."""


@pytest.fixture
def site(tmp_path):
    """Start, stop and start again, always with the same database file."""
    key, cert = tmp_path / "key.pem", tmp_path / "cert.pem"
    subprocess.run(  # noqa: S603
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1"]  # noqa: S607
        + ["-subj", "/CN=127.0.0.1", "-keyout", str(key), "-out", str(cert)],
        check=True,
        capture_output=True,
    )
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    env = {
        **os.environ,
        "BACKEND_SECRET_KEY": "only-for-tests-0123456789-abcdefghijklmnopqrstuvwxyz",
        "BACKEND_ALLOWED_HOSTS": "127.0.0.1",
        "BACKEND_DB": str(tmp_path / "leads.sqlite3"),
        "BACKEND_VISITOR_HEADER": "X-Visitor",
        "PUBLIC_OPERATOR": "Test Operator",
        "PUBLIC_CONTACT": "contact@example.com",
        "PUBLIC_PROVIDER": "Test Hosting",
        "PUBLIC_KEEP_DAYS": "14",
        "PORT": str(port),
        "BIND_ADDRESS": "127.0.0.1",
        # The first part is what Render sets by itself.
        "GUNICORN_CMD_ARGS": "--preload --access-logfile - --bind=0.0.0.0:10000"
        f" --keyfile {key} --certfile {cert}",
    }
    trust = ssl.create_default_context(cafile=str(cert))
    trust.check_hostname = False

    class Site:
        url = f"https://127.0.0.1:{port}"
        log = tmp_path / "server.log"
        process: subprocess.Popen

        def start(self):
            with self.log.open("a") as log:
                self.process = subprocess.Popen(  # noqa: S603
                    ["./deploy/start.sh"], cwd=settings.BASE_DIR, env=env, stdout=log, stderr=log
                )
            for _ in range(100):
                try:
                    urllib.request.urlopen(f"{self.url}/health/", context=trust, timeout=2)  # noqa: S310
                    return
                except urllib.error.URLError:
                    assert self.process.poll() is None, self.log.read_text()
                    time.sleep(0.1)
            raise AssertionError(self.log.read_text())

        def stop(self):
            self.process.terminate()
            self.process.wait(timeout=15)

        def manage(self, *command):
            python = settings.BASE_DIR / ".venv" / "bin" / "python"
            return subprocess.run(  # noqa: S603
                [python, "manage.py", *command, "--settings", "config.public_settings"],
                cwd=settings.BASE_DIR,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            ).stdout

    running = Site()
    running.start()
    yield running
    if running.process.poll() is None:
        running.stop()


def test_the_public_site_from_link_to_saved_lead_and_restart(site):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as tool:
        browser = tool.chromium.launch(channel="chrome")

        def visitor(address):
            context = browser.new_context(
                ignore_https_errors=True, extra_http_headers={"X-Visitor": address}
            )
            page = context.new_page()
            page.complaints, page.outside = [], []
            page.on("console", lambda m: page.complaints.append(m.text))
            page.on(
                "request",
                lambda r: r.url.startswith((site.url, "data:")) or page.outside.append(r.url),
            )
            return page

        def ask(page, email):
            page.goto(f"{site.url}/?creative_id=SIM-07")
            page.locator("#anfrage summary").first.click()
            page.get_by_label("Name").fill("Erika Beispiel")
            page.get_by_label("Unternehmen").fill("Musterwerk Test GmbH")
            page.get_by_label("E-Mail").fill(email)
            page.locator("#id_headcount").fill("120")
            page.get_by_role("button", name="Anfrage speichern").dblclick()
            page.wait_for_url(re.compile(r"/danke/"))

        page = visitor("203.0.113.9")
        page.goto(f"{site.url}/?creative_id=SIM-07")
        page.locator("#anfrage summary").first.click()
        assert "Test Operator" in page.locator("#anfrage").inner_text()
        page.locator("#rechner button").click()
        assert "3.600,00" in page.locator("#ergebnis table").inner_text()
        page.evaluate("document.fonts.ready")
        assert page.evaluate("[...document.fonts].map(f => f.status)") == ["loaded"]
        page.get_by_role("link", name="Bericht zum Drucken öffnen").click()
        # Both prove that the security policy allows our own style and script, and only those.
        assert page.get_by_role("button", name="Drucken").is_visible()
        assert page.locator(".costs").evaluate("e => getComputedStyle(e).display") == "grid"
        ask(page, "erika@example.com")
        assert page.locator("h1").inner_text() == "Gespeichert"
        assert (page.complaints, page.outside) == ([], [])
        page.evaluate(
            "const s = document.createElement('script'); s.textContent = 'window.bad = 1';"
            "document.body.append(s)"
        )
        assert page.evaluate("window.bad") is None

        site.stop()
        site.start()
        assert site.manage("export_leads").count("erika@example.com") == 1
        ask(visitor("203.0.113.10"), "max@example.com")
        assert '{"leads": 2}' in site.manage("export_leads")
        browser.close()
    log = site.log.read_text()
    assert "Traceback" not in log
    for private in ("example.com", "Erika", "203.0.113", "creative_id", "GET /"):
        assert private not in log
