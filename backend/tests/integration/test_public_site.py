"""The page as it would run in public: settings, limits, privacy text and the way into the CRM."""

import io
import os
import re
import subprocess
import sys
from datetime import timedelta

import pytest
from django.conf import settings as project
from django.core.management import CommandError, call_command
from django.db import DatabaseError
from django.test import Client
from django.utils import timezone

from crm.safety import external_action
from engines.inbound_engine.lead_capture import remove_expired
from inbound import views
from inbound.models import FollowUpTask, Lead

form_site = pytest.mark.urls("inbound.urls")
LEAD = {
    "submission_key": "k-1",
    "name": "Erika Beispiel",
    "company": "Musterwerk Test GmbH",
    "email": "erika@example.com",
    "headcount": "120",
    "creative_id": "SIM-07",
}
HOSTING = {
    "operator": "Test Operator",
    "contact": "contact@example.com",
    "provider": "Test Hosting, Test City",
    "keep_days": 14,
}


@pytest.fixture
def production(tmp_path):
    """Run code with the production settings in its own process and database."""
    complete = {
        "BACKEND_SECRET_KEY": "only-for-tests-0123456789-abcdefghijklmnopqrstuvwxyz",
        "BACKEND_ALLOWED_HOSTS": "lunch.example.com",
        "BACKEND_DB": str(tmp_path / "leads.sqlite3"),
        "BACKEND_VISITOR_HEADER": "X-Visitor",
        "PUBLIC_OPERATOR": "Test Operator",
        "PUBLIC_CONTACT": "contact@example.com",
        "PUBLIC_PROVIDER": "Test Hosting",
        "PUBLIC_KEEP_DAYS": "14",
    }

    def run(*command, **changes):
        clean = {k: v for k, v in os.environ.items() if k not in complete}
        env = {**clean, **complete, **changes, "DJANGO_SETTINGS_MODULE": "config.public_settings"}
        return subprocess.run(  # noqa: S603
            [sys.executable, *command],
            cwd=project.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BACKEND_SECRET_KEY", ""),
        ("BACKEND_SECRET_KEY", "too-short"),
        ("BACKEND_SECRET_KEY", "a" * 60),
        ("BACKEND_ALLOWED_HOSTS", ""),
        ("BACKEND_ALLOWED_HOSTS", " , "),
        ("BACKEND_ALLOWED_HOSTS", "*"),
        ("BACKEND_ALLOWED_HOSTS", ".example.com"),
        ("BACKEND_ALLOWED_HOSTS", "https://lunch.example.com"),
        ("BACKEND_DB", ""),
        ("BACKEND_DB", "leads.sqlite3"),
        ("BACKEND_DB", "/no/such/disk/leads.sqlite3"),
        ("BACKEND_VISITOR_HEADER", ""),
        ("BACKEND_VISITOR_HEADER", "x-forwarded-for"),
        ("PUBLIC_OPERATOR", ""),
        ("PUBLIC_CONTACT", " "),
        ("PUBLIC_PROVIDER", ""),
        ("PUBLIC_KEEP_DAYS", ""),
        ("PUBLIC_KEEP_DAYS", "0"),
        ("PUBLIC_KEEP_DAYS", "forever"),
    ],
)
def test_production_refuses_to_start_without_proper_settings(production, name, value):
    done = production("manage.py", "check", **{name: value})
    assert done.returncode != 0
    assert "The public site cannot start" in done.stderr
    assert name in done.stderr
    if len(value.strip()) > 3 and name == "BACKEND_SECRET_KEY":
        assert value not in done.stderr


def test_production_settings_pass_the_deployment_check(production):
    done = production("manage.py", "check", "--deploy")
    assert done.returncode == 0, done.stderr
    # Both speak about the whole domain, which belongs to the provider. See deploy/README.md.
    assert set(re.findall(r"security\.W\d+", done.stderr)) == {"security.W005", "security.W021"}


VISIT = """
import django; django.setup()
from django.core.management import call_command
from django.test import Client
call_command("migrate", verbosity=0)
from django.conf import settings
from django.db import connection
from inbound.models import FollowUpTask, Lead
https = {"HTTP_HOST": "lunch.example.com", "HTTP_X_FORWARDED_PROTO": "https"}
visitor = Client(enforce_csrf_checks=True, raise_request_exception=False)
"""


def test_production_logs_saved_and_deleted_requests_without_personal_data(production):
    done = production(
        "-c",
        VISIT
        + f"""
from datetime import timedelta
from django.utils import timezone
visitor.get("/", **https)
entry = {{**{LEAD!r}, "csrfmiddlewaretoken": visitor.cookies["csrftoken"].value}}
answer = visitor.post("/", entry, HTTP_REFERER="https://lunch.example.com/", **https)
print(answer.status_code, Lead.objects.count(), FollowUpTask.objects.count())
Lead.objects.update(created_at=timezone.now() - timedelta(days=15))
call_command("remove_expired_leads")
print(Lead.objects.count(), FollowUpTask.objects.count())
""",
    )
    assert done.stdout.split() == ["302", "1", "1", "Removed", "1", "expired", "leads.", "0", "0"]
    assert "Inbound test lead 1 saved" in done.stderr
    assert "Removed 1 expired leads" in done.stderr
    assert not [word for word in ("Erika", "Musterwerk", "erika@") if word in done.stderr]


def test_production_makes_no_spreadsheet_of_the_leads(production):
    done = production("-c", VISIT + 'call_command("export_leads", csv=True)')
    assert "Make the spreadsheet in your own CRM" in done.stderr
    assert done.returncode != 0 and done.stdout == ""


def test_production_serves_only_the_page_over_https(production):
    done = production(
        "-c",
        VISIT
        + """
page = visitor.get("/", **https)
print(page.status_code, settings.DEBUG, visitor.cookies["csrftoken"]["secure"])
print(page["Strict-Transport-Security"], page["X-Frame-Options"], page["X-Content-Type-Options"])
print(page["Referrer-Policy"], "unsafe" in page["Content-Security-Policy"])
plain = visitor.get("/", HTTP_HOST="lunch.example.com")
print(plain.status_code, plain["Location"])
print(visitor.get("/health/", HTTP_HOST="lunch.example.com").content)
print(visitor.get("/", **{**https, "HTTP_HOST": "evil.example.com"}).status_code)
paths = ["admin/", "admin/inbound/lead/", "crm/", "leads/", "static/x.css", "var/", ".env"]
print({visitor.get("/" + p, **https).status_code for p in paths})
print(sorted(app.label for app in django.apps.apps.get_app_configs()))
print(visitor.get("/schrift/figtree.ttf", **https).status_code)
print(visitor.get("/schrift/figtree-lizenz.txt", **https).status_code)
""",
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "200 False True",
        "max-age=2592000 DENY nosniff",
        "same-origin False",
        "301 https://lunch.example.com/",
        "b'ok'",
        "400",
        "{404}",
        "['crm', 'inbound']",
        "200",
        "200",
    ]


def test_leads_survive_a_restart_and_nothing_personal_is_logged(production):
    send = (
        VISIT
        + f"""
visitor.get("/", **https)
lead = dict({LEAD!r}, csrfmiddlewaretoken=visitor.cookies["csrftoken"].value)
print(visitor.post("/?headcount=4711", lead, HTTP_REFERER="https://lunch.example.com/",
                   HTTP_X_VISITOR="203.0.113.9", **https).status_code)
print(visitor.post("/", dict(lead, csrfmiddlewaretoken=""), **https).status_code)
print(visitor.post("/", dict(lead, headcount="0", submission_key="k-2"),
                   HTTP_REFERER="https://lunch.example.com/", **https).status_code)
with connection.cursor() as c: c.execute("ALTER TABLE inbound_followuptask RENAME TO gone")
print(visitor.post("/", dict(lead, submission_key="k-3"), HTTP_X_VISITOR="203.0.113.9",
                   HTTP_REFERER="https://lunch.example.com/", **https).status_code)
with connection.cursor() as c: c.execute("ALTER TABLE gone RENAME TO inbound_followuptask")
"""
    )
    done = production("-c", send)
    assert done.stdout.split() == ["302", "403", "400", "500"], done.stderr
    assert "Internal Server Error" in done.stderr  # Failures are visible.
    for private in ("Erika", "erika@", "Musterwerk", "203.0.113.9", "4711"):
        assert private not in done.stderr
    again = production(
        "-c", VISIT + "print(*Lead.objects.values_list('email', 'task__status', 'creative_id'))"
    )
    assert again.stdout.strip() == "('erika@example.com', 'open', 'SIM-07')", again.stderr


def test_production_needs_no_ai_or_research_packages(production):
    code = (
        VISIT
        + """
import sys
visitor.get("/bericht/", **https)
call_command("export_leads")
heavy = {"PIL", "osmium", "imageio_ffmpeg", "urllib3", "certifi"}
heavy |= {"discovery", "outreach", "creative", "core"}
print(sorted(heavy & {name.split(".")[0] for name in sys.modules}))
print(sorted(name for name in sys.modules if name.startswith("engines.") and "inbound" not in name))
"""
    )
    done = production("-c", code)
    assert done.stdout.splitlines() == ['{"leads": 0}', "[]", "[]"], done.stderr


def post(client, key, address, **changes):
    entry = {**LEAD, "submission_key": key, **changes}
    return client.post("/", entry, HTTP_X_VISITOR=address).status_code


@pytest.fixture
def limits(settings, monkeypatch, db):
    settings.HOSTING = HOSTING
    settings.VISITOR_ADDRESS = "HTTP_X_VISITOR"
    monkeypatch.setitem(views.SETTINGS, "new_requests_per_visitor_per_hour", 2)


@form_site
def test_one_busy_visitor_does_not_block_another(client, limits):
    assert [post(client, f"a{n}", "203.0.113.9") for n in range(4)] == [302, 302, 429, 429]
    assert post(client, "b1", "203.0.113.10") == 302
    assert (Lead.objects.count(), FollowUpTask.objects.count()) == (3, 3)
    # A retry of a saved request is still answered as saved, even above the limit.
    assert post(client, "a0", "203.0.113.9") == 302
    assert Lead.objects.count() == 3


@form_site
def test_retries_and_mistakes_do_not_use_up_the_limit(client, limits):
    assert [post(client, "a0", "203.0.113.9") for _ in range(5)] == [302] * 5
    assert post(client, "bad", "203.0.113.9", email="wrong") == 400
    assert post(client, "a1", "203.0.113.9") == 302
    assert Lead.objects.count() == 2


@form_site
def test_addresses_that_belong_to_one_visitor_count_together(client, limits):
    same = ["2001:db8:1:2::1", "2001:db8:1:2:ffff::9", "2001:db8:1:ff::3"]
    assert [post(client, f"v6-{n}", a) for n, a in enumerate(same)] == [302, 302, 429]
    assert post(client, "v6-other", "2001:db8:1:100::1") == 302
    mapped = ["198.51.100.7", "::ffff:198.51.100.7", "198.51.100.7"]
    assert [post(client, f"m-{n}", a) for n, a in enumerate(mapped)] == [302, 302, 429]


@form_site
def test_a_forged_forwarding_list_changes_nothing(client, limits):
    codes = [
        client.post(
            "/",
            {**LEAD, "submission_key": f"f{n}"},
            HTTP_X_VISITOR="203.0.113.9",
            HTTP_X_FORWARDED_FOR=f"10.0.0.{n}",
        ).status_code
        for n in range(3)
    ]
    assert codes == [302, 302, 429]


@form_site
def test_all_visitors_together_are_limited_too(client, limits, monkeypatch):
    monkeypatch.setitem(views.SETTINGS, "new_requests_per_hour", 2)
    codes = [post(client, f"c{n}", f"203.0.113.{n}") for n in range(3)]
    assert codes == [302, 302, 429]


@form_site
@pytest.mark.parametrize("name", ["Erika\nBcc: x", "Erika\tB", "Erika\u2028B"])
def test_names_are_one_line(client, db, name):
    assert client.post("/", {**LEAD, "name": name}).status_code == 400
    assert not Lead.objects.exists()


@form_site
def test_large_requests_are_refused_before_reading(client, db, settings):
    settings.MIDDLEWARE = ["inbound.middleware.PublicPageMiddleware", *settings.MIDDLEWARE]
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 20_000
    upload = {**LEAD, "file": io.BytesIO(b"x" * 30_000)}
    assert Client().post("/", upload).status_code == 413
    assert not Lead.objects.exists()


@form_site
def test_privacy_text_says_where_entries_really_go(client, db, settings):
    local = client.get("/").content.decode()
    assert "Sie bleiben auf diesem Rechner" in local
    assert "Nach 14 Tagen werden sie gelöscht, sobald dort jemand die Anfragen öffnet" in local
    settings.HOSTING = HOSTING
    for path in ("/", "/bericht/", "/danke/"):
        page = client.get(path, views.SETTINGS["examples"]).content.decode()
        assert "Unabhängiger Prototyp" in page
        assert "auf diesem Rechner" not in page
        assert "lokal gespeichert" not in page
    public = client.get("/").content.decode()
    for promised in ("Test Operator", "contact@example.com", "Test Hosting, Test City", "14 Tagen"):
        assert promised in public
    assert "nicht automatisch gelöscht" not in public


@form_site
@pytest.mark.parametrize(
    ("language", "parts"),
    [
        (
            "de",
            ("Art. 6 Abs. 1 Buchst. f DSGVO", "freiwillig", "Auskunft", "Berichtigung", "Löschung")
            + (
                "Einschränkung",
                "Datenübertragbarkeit",
                "widersprechen",
                "Datenschutzbehörde",
                "Zugriffsprotokoll",
            ),
        ),
        (
            "en",
            ("Art. 6(1)(f) GDPR", "voluntary", "access", "correction", "deletion", "restriction")
            + ("portability", "object", "data protection authority", "access log"),
        ),
    ],
)
def test_the_hosted_notice_names_basis_and_rights(client, db, settings, language, parts):
    settings.HOSTING = HOSTING
    page = client.get("/", {"lang": language}).content.decode()
    for part in parts:
        assert part in page, part
    # The copy in the CRM goes by itself when the requests are opened there, not by hand.
    assert "von Hand" not in page and "by hand" not in page


def test_the_crm_never_keeps_a_request_longer_than_the_website_promised(
    db, run_command, monkeypatch, settings
):
    aged("k-1", 1)
    settings.HOSTING = {**HOSTING, "keep_days": 7}
    lines = run_command("export_leads")
    Lead.objects.all().delete()
    settings.HOSTING = None  # From here on this is the private CRM.
    settings.LEAD_KEEP_DAYS = 14
    with pytest.raises(CommandError, match="LEAD_KEEP_DAYS=7"):
        move(monkeypatch, run_command, lines)
    assert not Lead.objects.exists()
    settings.LEAD_KEEP_DAYS = 7
    assert move(monkeypatch, run_command, lines) == "new: 1, known: 0, edited here: 0"
    settings.LEAD_KEEP_DAYS = 3  # Shorter is always fine.
    assert move(monkeypatch, run_command, lines) == "new: 0, known: 1, edited here: 0"


def test_an_older_website_is_named_as_the_reason(db, run_command, monkeypatch):
    aged("k-1", 1)
    lines = run_command("export_leads").replace(', "keep_days": 14', "")
    Lead.objects.all().delete()
    with pytest.raises(CommandError, match="older version"):
        move(monkeypatch, run_command, lines)
    assert not Lead.objects.exists()


def aged(key, days):
    lead = Lead.objects.create(**{**LEAD, "headcount": 120, "submission_key": key})
    FollowUpTask.objects.create(lead=lead)
    Lead.objects.filter(pk=lead.pk).update(created_at=timezone.now() - timedelta(days=days))


@form_site
def test_the_health_check_keeps_the_deletion_promise(client, db, settings):
    aged("old", 15)
    aged("recent", 13)
    assert client.get("/health/").content == b"ok"
    assert Lead.objects.count() == 2  # The private CRM promises no deadline.
    settings.HOSTING = HOSTING
    assert client.get("/health/").content == b"ok"
    assert [t.lead.submission_key for t in FollowUpTask.objects.all()] == ["recent"]
    assert remove_expired(14) == 0


@form_site
def test_a_failing_cleanup_is_logged_but_keeps_the_page_up(
    client, db, settings, monkeypatch, caplog
):
    def fail(days):
        raise DatabaseError("disk full")

    monkeypatch.setattr(views, "remove_expired", fail)
    settings.HOSTING = HOSTING
    assert client.get("/health/").status_code == 200
    assert "Expired leads could not be removed" in caplog.text


def move(monkeypatch, run_command, lines):
    monkeypatch.setattr("sys.stdin", io.StringIO(lines))
    return run_command("import_leads").strip()


def test_hosted_leads_arrive_once_in_the_private_crm(db, run_command, monkeypatch, admin_client):
    aged("k-1", 3)
    aged("k-2", 1)
    before = list(Lead.objects.values_list("submission_key", "creative_id", "created_at"))
    lines = run_command("export_leads")
    Lead.objects.all().delete()  # From here on this database plays the private CRM.
    assert move(monkeypatch, run_command, lines) == "new: 2, known: 0, edited here: 0"
    assert list(Lead.objects.values_list("submission_key", "creative_id", "created_at")) == before
    assert FollowUpTask.objects.filter(status="open").count() == 2
    FollowUpTask.objects.filter(lead__submission_key="k-1").update(status="done")
    Lead.objects.filter(submission_key="k-2").update(company="Corrected GmbH")
    assert move(monkeypatch, run_command, lines) == "new: 0, known: 1, edited here: 1"
    assert FollowUpTask.objects.get(lead__submission_key="k-1").status == "done"
    assert Lead.objects.get(submission_key="k-2").company == "Corrected GmbH"
    assert FollowUpTask.objects.count() == 2
    assert external_action(approved=True, requested_mode="live").external_actions == 0


@pytest.mark.parametrize(
    "bad",
    [
        "not json erika@example.com",
        "[]",
        '{"email": "erika@example.com"}',
        '{"submission_key": "k", "name": "E", "company": "M", "email": "erika@", "headcount": 1,'
        ' "creative_id": "", "created_at": "2026-12-28T10:00:00+00:00"}',
        '{"submission_key": "k", "name": "E", "company": "M", "email": "erika@example.com",'
        ' "headcount": 1, "creative_id": "", "created_at": "2026-12-28T10:00:00"}',
    ],
)
def test_a_damaged_transfer_imports_nothing_and_repeats_nothing(db, run_command, monkeypatch, bad):
    aged("k-1", 1)
    good = run_command("export_leads")
    Lead.objects.all().delete()
    with pytest.raises(CommandError, match="Line 2 is not a valid lead") as error:
        move(monkeypatch, run_command, good.splitlines()[0] + "\n" + bad + '\n{"leads": 2}\n')
    assert "erika" not in str(error.value)
    assert not Lead.objects.exists()


def test_an_empty_or_cut_off_transfer_is_an_error(db, run_command, monkeypatch):
    aged("k-1", 2)
    aged("k-2", 1)
    lines = run_command("export_leads").splitlines(keepends=True)
    Lead.objects.all().delete()
    for part in ("", "\n", lines[0], "".join(lines[:2]), lines[0] + lines[2], "Permission denied"):
        with pytest.raises(CommandError, match="empty or cut off"):
            move(monkeypatch, run_command, part)
    assert not Lead.objects.exists()
    assert move(monkeypatch, run_command, '{"leads": 0}\n') == "new: 0, known: 0, edited here: 0"


@form_site
def test_a_wrong_visitor_header_is_reported_without_the_address(client, limits, caplog):
    assert client.post("/", LEAD, REMOTE_ADDR="203.0.113.9").status_code == 302
    assert "HTTP_X_VISITOR holds no visitor address" in caplog.text
    assert "203.0.113.9" not in caplog.text


@form_site
def test_the_local_form_has_no_visitor_limit(client, limits, settings):
    settings.HOSTING = None
    assert [post(client, f"l{n}", "203.0.113.9") for n in range(4)] == [302] * 4


def test_lead_spreadsheet_cannot_calculate(db, run_command):
    aged("k-1", 1)
    Lead.objects.update(name="=HYPERLINK(1)", company="+cmd|' /C calc'!A0")
    sheet = run_command("export_leads", csv=True)
    assert "'=HYPERLINK(1)" in sheet
    assert "'+cmd" in sheet
    assert not re.search(r"(^|[,;\"])[=+@-]", sheet, re.M)
    Lead.objects.update(company='x;"=1+1;')  # A quote after the separator hides the formula.
    assert ';""\'=1+1;' in run_command("export_leads", csv=True)


def test_one_person_can_be_removed_by_key(db, run_command):
    aged("k-1", 1)
    aged("k-2", 1)
    run_command("remove_lead", "k-1")
    assert list(FollowUpTask.objects.values_list("lead__submission_key", flat=True)) == ["k-2"]
    with pytest.raises(CommandError):
        call_command("remove_lead", "k-1")
