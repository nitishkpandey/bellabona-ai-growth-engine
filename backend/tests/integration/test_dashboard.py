"""The dashboard's page, its files and who gets them. The look is tested in a browser, tests/e2e."""

import pytest
from django.contrib.auth.models import Permission, User
from django.urls import reverse

from crm.models import CampaignRun
from tests.integration.test_launch_plan import scored  # noqa: F401
from tests.integration.test_navigation import SECTIONS, navigation
from tests.integration.test_operator_actions import demo, save_campaign  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

PAGE, API = "/dashboard/", "/api/v1/overview/"


@pytest.fixture
def built(settings, tmp_path):
    settings.DASHBOARD_DIST = tmp_path / "dist"
    (settings.DASHBOARD_DIST / "assets").mkdir(parents=True)
    (settings.DASHBOARD_DIST / "index.html").write_text(
        "<html><head><title>Overview</title></head></html>"
    )
    (settings.DASHBOARD_DIST / "assets" / "app.js").write_text("start()")
    (tmp_path / "private.txt").write_text("private")


@pytest.fixture
def not_built(settings, tmp_path):
    settings.DASHBOARD_DIST = tmp_path / "nothing"


def test_only_staff_get_the_page_and_its_files(db, built, client):
    visitor = User.objects.create_user("visitor")
    for person in (None, visitor):
        if person:
            client.force_login(person)
        for address in (PAGE, f"{PAGE}assets/app.js"):
            answer = client.get(address)
            assert answer.status_code == 302
            assert answer.url.startswith(f"{reverse('admin:login')}?next=/dashboard/")


def test_the_page_brings_the_token_its_forms_need(built, admin_client):
    answer = admin_client.get(PAGE)
    assert answer.status_code == 200 and b"<title>Overview</title>" in answer.content
    assert answer["Content-Type"].startswith("text/html")
    assert "no-store" in answer["Cache-Control"]
    assert answer.cookies["csrftoken"].value
    script = admin_client.get(f"{PAGE}assets/app.js")
    assert b"".join(script.streaming_content) == b"start()"
    assert "javascript" in script["Content-Type"]


@pytest.mark.parametrize(
    "name", ["../index.html", "../../private.txt", "%2e%2e/%2e%2e/private.txt", "..", ""]
)
def test_no_file_outside_the_assets_is_served(built, admin_client, name):
    assert admin_client.get(f"{PAGE}assets/{name}").status_code in (400, 404)


def test_signing_in_leads_to_the_dashboard(built, client, admin_user):
    login = {"username": admin_user.username, "password": "password"}
    start = reverse("admin:index")
    assert client.post(f"{reverse('admin:login')}?next={start}", login).url == PAGE
    client.logout()
    leads = reverse("admin:crm_campaignrun_changelist")
    assert (
        client.post(f"{reverse('admin:login')}?next={leads}", login | {"next": leads}).url == leads
    )


def test_overview_leads_to_the_dashboard(built, admin_client):
    names, active = navigation(admin_client, reverse("admin:outreach_draft_changelist"))
    assert (names, active) == (SECTIONS, "Outreach")
    page = admin_client.get(reverse("admin:outreach_draft_changelist")).content.decode()
    assert f'<a href="{PAGE}">Overview</a>' in page
    assert (
        admin_client.get(reverse("admin:index")).status_code == 200
    )  # The old address still works.


def test_without_the_built_files_the_old_overview_stays(not_built, admin_client):
    start = reverse("admin:index")
    assert admin_client.get(PAGE).url == start
    page = admin_client.get(reverse("admin:outreach_draft_changelist")).content.decode()
    assert f'<a href="{start}">Overview</a>' in page


@pytest.mark.urls("inbound.urls")
def test_the_public_calculator_has_no_dashboard(built, admin_client):
    assert admin_client.get(PAGE).status_code == 404


def test_the_answer_names_the_run_and_where_to_go(built, demo, admin_client):  # noqa: F811
    answer = admin_client.get(API).json()
    run = CampaignRun.objects.get()
    assert [link["label"] for link in answer["sections"]] == SECTIONS
    assert answer["sections"][0]["url"] == PAGE
    assert (answer["user"], answer["may_see_campaigns"]) == ("admin", True)
    (campaign,) = answer["campaigns"]
    assert campaign["saved_at"].startswith(run.created_at.strftime("%Y-%m-%dT"))
    assert campaign["synthetic"] is True and campaign["notes"] == []
    states = [(row["name"], row["state"]) for row in campaign["employers"]]
    assert states[0] == ("Demo Ahorn Software GmbH", "ready")
    assert [state for _, state in states] == ["ready"] * 3 + ["incomplete", "rejected"]
    assert "site headcount" in campaign["employers"][3]["missing"]
    addresses = [row["url"] for row in campaign["employers"]] + [
        campaign["links"][name] for name in ("run", "campaign", "drafts", "launch_plan")
    ]
    assert str(run.pk) in campaign["links"]["run"]
    for address in addresses:
        assert admin_client.get(address).status_code == 200, address


def test_no_link_leads_to_a_page_this_person_may_not_open(built, demo, client):  # noqa: F811
    clerk = User.objects.create_user("clerk", is_staff=True)
    client.force_login(clerk)
    answer = client.get(API).json()
    assert (answer["may_see_campaigns"], answer["campaigns"], answer["engines"]) == (False, [], [])
    assert [link["label"] for link in answer["sections"]] == ["Overview"]
    names = ("view_campaign", "view_scoreresult", "view_researchrank")
    clerk.user_permissions.set(Permission.objects.filter(codename__in=names))
    (campaign,) = client.get(API).json()["campaigns"]
    links = campaign["links"]
    assert (links["run"], links["drafts"], links["refresh"]) == (None, None, None)
    for address in (links["campaign"], links["launch_plan"], campaign["employers"][0]["url"]):
        assert client.get(address).status_code == 200


def test_a_changed_campaign_never_keeps_the_old_run(built, demo, admin_client):  # noqa: F811
    save_campaign(admin_client, demo, persona="CFO")
    (campaign,) = admin_client.get(API).json()["campaigns"]
    assert (campaign["persona"], campaign["state"]) == ("CFO", "no_saved_run")
    assert (campaign["saved_at"], campaign["synthetic"], campaign["employers"]) == (None, None, [])
    assert campaign["links"]["run"] is None and campaign["links"]["drafts"] is None
    assert campaign["links"]["refresh"] == reverse("admin:campaign_refresh", args=[demo.pk])


def test_ranking_a_campaign_returns_to_that_campaign(built, demo, admin_client):  # noqa: F811
    answer = admin_client.post(reverse("admin:campaign_refresh", args=[demo.pk]))
    assert answer.url == f"{PAGE}?campaign={demo.pk}"


def test_signing_in_again_returns_to_the_chosen_campaign(db, built, client):
    assert client.get(f"{PAGE}?campaign=7").url.endswith("?next=/dashboard/%3Fcampaign%3D7")


def test_a_run_without_a_research_order_says_so(built, scored, admin_client):  # noqa: F811
    scored([("a", {}), ("b", {})])
    (campaign,) = admin_client.get(API).json()["campaigns"]
    assert (campaign["companies"], campaign["ready"], campaign["employers"]) == (2, 0, [])
    assert "never put in research order" in campaign["notes"][-1]


def test_a_city_without_employers_is_not_called_unranked(built, demo, admin_client):  # noqa: F811
    save_campaign(admin_client, demo, city="Hamburg")
    admin_client.post(reverse("admin:campaign_refresh", args=[demo.pk]))
    (campaign,) = admin_client.get(API).json()["campaigns"]
    assert (campaign["state"], campaign["companies"]) == ("completed", 0)
    assert len(campaign["notes"]) == 1 and "No data source covers Hamburg" in campaign["notes"][0]


def test_the_empty_list_of_runs_leads_to_the_dashboard(built, admin_client):
    page = admin_client.get(reverse("admin:crm_campaignrun_changelist")).content.decode()
    assert "No run is saved yet" in page and f'<a href="{PAGE}">overview</a>' in page


def test_the_admin_start_page_does_not_repeat_the_dashboard(built, demo, admin_client):  # noqa: F811
    page = admin_client.get("/admin/").content.decode()
    assert "All CRM tables" in page and reverse("admin:crm_company_changelist") in page
    assert "Rank and draft" not in page
