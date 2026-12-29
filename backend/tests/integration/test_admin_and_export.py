import ast
import csv
import io
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.urls import get_resolver, reverse

from crm.models import Campaign, CampaignRun, Company, Contact, Site
from engines.lead_engine.verification import run_campaign

BACKEND = Path(__file__).resolve().parent.parent.parent


def rows_of(text):
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


@pytest.mark.parametrize(
    "name", ["campaign", "company", "site", "evidence", "contact", "campaignrun", "scoreresult"]
)
def test_anonymous_and_non_staff_are_sent_to_login(name, client, db):
    url = reverse(f"admin:crm_{name}_changelist")
    get_user_model().objects.create_user("plain", password="x-long-password")
    for login in (False, True):
        if login:
            client.login(username="plain", password="x-long-password")
        response = client.get(url)
        assert response.status_code == 302
        assert "/admin/login/" in response["Location"]


def test_the_admin_the_staff_api_and_the_dashboard_are_the_only_routes():
    routes = [str(p.pattern) for p in get_resolver().url_patterns]
    records = ("campaigns/<int:campaign>/", "campaigns/<int:campaign>/save/")
    records += ("contacts/<int:contact>/erase/",)
    pages = (
        "leads/",
        "leads/<uuid:run>/",
        "leads/<uuid:run>/<int:result>/",
        "outreach/",
        "outreach/<int:draft>/",
        "voice/",
        "creatives/",
        "creatives/<int:creative>/",
        "inbound/",
    )
    changes = {
        "leads/<uuid:run>/": ["leads/<uuid:run>/export/"],
        "outreach/<int:draft>/": ["outreach/<int:draft>/text/", "outreach/<int:draft>/review/"],
        "creatives/<int:creative>/": ["creatives/<int:creative>/release/"],
        "inbound/": ["inbound/<int:lead>/delete/", "inbound/tasks/<int:task>/"],
    }
    api = [name for page in pages for name in (page, *changes.get(page, []))]
    assert routes == [
        "admin/",
        "api/v1/overview/",
        *(f"api/v1/{name}" for name in (*records, *api)),
        "dashboard/",
        "dashboard/campaign/<int:campaign>/",
        *(f"dashboard/{name}" for name in pages),
        "dashboard/assets/<str:name>",
    ]


def test_anonymous_cannot_trigger_a_run(client, research):
    client.post(
        reverse("admin:crm_campaign_changelist"),
        {"action": "score_research", "_selected_action": [research.pk]},
    )
    assert CampaignRun.objects.count() == 0


def test_admin_runs_scoring_searches_filters_and_exports(admin_client, research):
    admin_client.post(
        reverse("admin:crm_campaign_changelist"),
        {"action": "score_research", "_selected_action": [research.pk]},
    )
    run = CampaignRun.objects.get()
    results = reverse("admin:crm_scoreresult_changelist")
    page = admin_client.get(
        results,
        {
            "eligibility__exact": "review",
            "city": "Nürnberg",
            "industry": "finance",
            "q": "Sparkasse",
        },
    )
    assert page.status_code == 200
    assert page.context["cl"].result_count == 1
    detail = admin_client.get(
        reverse("admin:crm_scoreresult_change", args=[run.results.get(site_ref="datev-pa").pk])
    ).content.decode()
    assert "Staff at this site is unknown" in detail
    assert 'href="https://karriere.datev.de/' in detail
    exported = admin_client.post(
        reverse("admin:crm_campaignrun_changelist"),
        {"action": "export_csv", "_selected_action": [run.pk]},
    )
    assert exported["Content-Type"].startswith("text/csv")
    assert len(rows_of(exported.content.decode())) == 5


@pytest.mark.parametrize("name", ["campaign", "company", "site", "evidence", "contact"])
def test_admin_forms_open(name, admin_client, research):
    from django.apps import apps

    record = apps.get_model("crm", name).objects.first()
    assert (
        admin_client.get(reverse(f"admin:crm_{name}_change", args=[record.pk])).status_code == 200
    )
    assert admin_client.get(reverse(f"admin:crm_{name}_changelist"), {"q": "a"}).status_code == 200


def test_admin_shows_invalid_campaign_as_a_form_error(admin_client, campaign):
    url = reverse("admin:crm_campaign_change", args=[campaign.pk])
    form = admin_client.get(url).context["adminform"].form
    data = {k: "" if v is None else v for k, v in form.initial.items()}
    for name in form.fields:
        data[name] = form[name].value() if form[name].value() is not None else ""
    assert admin_client.post(url, {**data, "min_employees_at_site": 200}).status_code == 302
    assert Campaign.objects.get().min_employees_at_site == 200
    rejected = admin_client.post(url, {**data, "weight_buyer": 11})
    assert rejected.status_code == 200
    assert b"add up to 100" in rejected.content


def test_admin_cannot_alter_a_run(admin_client, research):
    run = run_campaign(research, "research")
    for name, pk in (("campaignrun", run.pk), ("scoreresult", run.results.first().pk)):
        assert (
            admin_client.post(reverse(f"admin:crm_{name}_change", args=[pk]), {}).status_code == 403
        )
        assert (
            admin_client.post(
                reverse(f"admin:crm_{name}_delete", args=[pk]), {"post": "yes"}
            ).status_code
            == 403
        )


def test_export_is_ranked_and_neutralises_malicious_names(campaign, make_site, run_command):
    site = make_site(address='=HYPERLINK("https://evil.example","x")')
    Company.objects.filter(pk=site.company_id).update(name="@evil")
    run_campaign(campaign, "research")
    row = rows_of(run_command("export_run"))[0]
    assert row["company"] == "'@evil"
    assert row["address"].startswith("'=HYPERLINK")


def test_research_export_content(research, run_command):
    run_campaign(research, "research")
    rows = rows_of(run_command("export_run"))
    assert [r["rank"] for r in rows] == ["1", "2", "3", "4", "5"]
    ids = [r["site_id"] for r in rows]
    assert ids[0] == "datev-pa"
    assert ids[-1] == "nergie-plaerrer"
    assert rows[0]["site_staff"] == "unknown"
    assert rows[0]["contact_lunch_authority"] == "unconfirmed"
    assert {r["qualified"] for r in rows} == {"no"}
    assert {r["outbound_allowed"] for r in rows} == {"no"}


def test_synthetic_run_is_not_exported_by_default(synthetic, run_command):
    run = run_campaign(synthetic, "synthetic")
    with pytest.raises(CommandError):
        call_command("export_run")
    with pytest.raises(CommandError, match="synthetic"):
        call_command("export_run", run=str(run.pk))
    rows = rows_of(run_command("export_run", run=str(run.pk), allow_test_data=True))
    assert {r["data_class"] for r in rows} == {"synthetic"}


def source_files():
    return [p for folder in ("crm", "config", "engines") for p in (BACKEND / folder).rglob("*.py")]


def test_no_campaign_value_is_hardcoded(config):
    banned = [
        config["city"],
        "Nuremberg",
        config["region"],
        config["persona"],
        "CFO",
        "790",
        "1040",
    ]
    for path in source_files():
        text = path.read_text(encoding="utf-8")
        assert not [word for word in banned if word in text], path


def test_no_code_can_reach_the_network():
    banned = {
        "requests",
        "httpx",
        "aiohttp",
        "smtplib",
        "socket",
        "ftplib",
        "twilio",
        "selenium",
        "playwright",
        "subprocess",
        "http",
        "urllib3",
    }
    for path in source_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert name.split(".")[0] not in banned, path
                assert name not in ("urllib.request", "django.core.mail"), path


def test_migrations_are_complete_on_a_clean_database(db, run_command):
    run_command("makemigrations", check=True, dry_run=True)
    assert Site.objects.count() == 0


def test_a_printed_export_hides_the_names_that_the_file_holds(research, run_command, tmp_path):
    site = Site.objects.get(site_id="datev-pa")
    site.company.contacts.all().delete()
    Contact.objects.create(
        company=site.company,
        name="Erika Beispiel",
        role="HR Manager",
        checked_on="2026-12-28",
        source_url="https://example.com/team",
    )
    run_campaign(research, "research")
    assert "Erika Beispiel" not in run_command("export_run")
    run_command("export_run", output=str(tmp_path / "run.csv"))
    assert "Erika Beispiel" in (tmp_path / "run.csv").read_text(encoding="utf-8")
