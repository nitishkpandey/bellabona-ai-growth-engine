"""The dashboard's page, its files and who gets them. The look is tested in a browser, tests/e2e."""

import pytest
from django.contrib.auth.models import Permission, User
from django.urls import reverse

from creative.models import CreativeVersion
from crm.models import CampaignRun
from engines.outreach_engine.voice import create_call
from outreach.models import Draft
from tests.integration.test_campaign_settings import save_settings
from tests.integration.test_launch_plan import scored  # noqa: F401
from tests.integration.test_navigation import SECTIONS, navigation
from tests.integration.test_operator_actions import filled  # noqa: F401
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
    """Company records have no page on the dashboard, so they stay in the admin."""
    company = reverse("admin:crm_company_changelist")
    assert navigation(admin_client, company) == (SECTIONS, "Leads")
    assert f'<a href="{PAGE}">Overview</a>' in admin_client.get(company).content.decode()


def test_the_address_of_every_old_page_leads_to_its_new_one(built, filled, admin_client):  # noqa: F811
    run, draft = CampaignRun.objects.get(), Draft.objects.all()[0]
    ad = CreativeVersion.objects.all()[0]
    result = run.results.all()[0]
    call = create_call(filled, "Acme", "en")
    moved = {
        "/admin/": PAGE,
        "/admin/crm/": PAGE,
        "/admin/crm/campaign/": PAGE,
        f"/admin/crm/campaign/{filled.pk}/change/": f"{PAGE}campaign/{filled.pk}/",
        "/admin/crm/campaignrun/": f"{PAGE}leads/",
        f"/admin/crm/campaignrun/{run.pk}/change/": f"{PAGE}leads/{run.pk}/",
        f"/admin/crm/scoreresult/{result.pk}/change/": f"{PAGE}leads/{run.pk}/{result.pk}/",
        "/admin/outreach/draft/": f"{PAGE}outreach/",
        f"/admin/outreach/draft/{draft.pk}/change/": f"{PAGE}outreach/{draft.pk}/",
        "/admin/outreach/voicecall/": f"{PAGE}voice/",
        f"/admin/outreach/voicecall/{call.pk}/change/": f"{PAGE}voice/",
        "/admin/creative/creativeversion/": f"{PAGE}creatives/",
        f"/admin/creative/creativeversion/{ad.pk}/change/": f"{PAGE}creatives/{ad.pk}/",
        "/admin/inbound/lead/": f"{PAGE}inbound/",
    }
    for old, new in moved.items():
        assert admin_client.get(old).headers.get("Location") == new, old
        assert admin_client.get(new).status_code == 200, new
    assert admin_client.get("/admin/crm/campaign/x/change/").status_code != 500


def test_an_old_address_tells_a_stranger_nothing(db, built, client):
    for person in (None, User.objects.create_user("visitor")):
        if person:
            client.force_login(person)
        assert "/admin/login/" in client.get("/admin/crm/campaign/1/change/").url


def test_without_the_built_files_the_old_overview_stays(not_built, admin_client):
    start = reverse("admin:index")
    assert admin_client.get(PAGE).url == start
    page = admin_client.get(reverse("admin:outreach_draft_changelist")).content.decode()
    assert f'<a href="{start}">Overview</a>' in page


@pytest.mark.urls("inbound.urls")
def test_the_public_calculator_has_no_dashboard(built, admin_client):
    assert admin_client.get(PAGE).status_code == 404


def test_the_answer_names_the_run_and_where_to_go(built, filled, admin_client):  # noqa: F811
    answer = admin_client.get(API).json()
    run = CampaignRun.objects.get()
    assert [link["label"] for link in answer["sections"]] == SECTIONS
    assert answer["sections"][0]["url"] == PAGE
    assert (answer["user"], answer["may_see_campaigns"]) == ("admin", True)
    (campaign,) = answer["campaigns"]
    assert campaign["saved_at"].startswith(run.created_at.strftime("%Y-%m-%dT"))
    assert campaign["synthetic"] is True and campaign["notes"] == []
    states = [(row["name"], row["state"]) for row in campaign["employers"]]
    assert states[0] == ("Example Ahorn Software GmbH", "ready")
    assert [state for _, state in states] == ["ready"] * 3 + ["incomplete", "rejected"]
    assert "site headcount" in campaign["employers"][3]["missing"]
    addresses = [row["url"] for row in campaign["employers"]] + [
        campaign["links"][name] for name in ("run", "campaign", "drafts", "launch_plan")
    ]
    assert str(run.pk) in campaign["links"]["run"]
    for address in addresses:
        assert admin_client.get(address).status_code == 200, address


def test_no_link_leads_to_a_page_this_person_may_not_open(built, filled, client):  # noqa: F811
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
    assert {employer["url"] for employer in campaign["employers"]} == {None}  # They are in a run.
    for address in (links["campaign"], links["launch_plan"]):
        assert client.get(address).status_code == 200


def test_a_changed_campaign_never_keeps_the_old_run(built, filled, admin_client):  # noqa: F811
    save_settings(admin_client, filled, persona="CFO")
    (campaign,) = admin_client.get(API).json()["campaigns"]
    assert (campaign["persona"], campaign["state"]) == ("CFO", "no_saved_run")
    assert (campaign["saved_at"], campaign["synthetic"], campaign["employers"]) == (None, None, [])
    assert campaign["links"]["run"] is None and campaign["links"]["drafts"] is None
    assert campaign["links"]["refresh"] == reverse("admin:campaign_refresh", args=[filled.pk])


def test_ranking_a_campaign_returns_to_that_campaign(built, filled, admin_client):  # noqa: F811
    answer = admin_client.post(reverse("admin:campaign_refresh", args=[filled.pk]))
    assert answer.url == f"{PAGE}?campaign={filled.pk}"


def test_signing_in_again_returns_to_the_chosen_campaign(db, built, client):
    assert client.get(f"{PAGE}?campaign=7").url.endswith("?next=/dashboard/%3Fcampaign%3D7")


def test_a_run_without_a_research_order_says_so(built, scored, admin_client):  # noqa: F811
    scored([("a", {}), ("b", {})])
    (campaign,) = admin_client.get(API).json()["campaigns"]
    assert (campaign["companies"], campaign["ready"], campaign["employers"]) == (2, 0, [])
    assert "never put in research order" in campaign["notes"][-1]


def test_a_city_without_employers_is_not_called_unranked(built, filled, admin_client):  # noqa: F811
    save_settings(admin_client, filled, city="Hamburg")
    admin_client.post(reverse("admin:campaign_refresh", args=[filled.pk]))
    (campaign,) = admin_client.get(API).json()["campaigns"]
    assert (campaign["state"], campaign["companies"]) == ("completed", 0)
    assert len(campaign["notes"]) == 1 and "No data source covers Hamburg" in campaign["notes"][0]
