"""GET /api/v1/overview/: the same numbers as the start page, for the same people, read-only."""

import re

import pytest
from django.apps import apps
from django.contrib.auth.models import Permission, User
from django.core import serializers
from django.test import Client
from django.urls import reverse

from crm.models import Campaign, CampaignRun
from engines.lead_engine.verification import run_campaign
from outreach.models import Draft
from tests.integration.test_launch_plan import scored  # noqa: F401
from tests.integration.test_operator_actions import filled, refresh, save_campaign  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

URL = "/api/v1/overview/"
OUR_APPS = ("crm", "outreach", "discovery", "creative", "inbound")
MISSING = {"run_id": None, "companies": None, "ready": None, "drafts": None, "qualified": None}


def stored():
    """Every record of the project as text."""
    models = [model for name in OUR_APPS for model in apps.get_app_config(name).get_models()]
    return [serializers.serialize("json", model.objects.order_by("pk")) for model in models]


def ask(client):
    answer = client.get(URL)
    assert answer.status_code == 200
    (only,) = answer.json()["campaigns"]
    return only


def shown(client):
    """The numbers as the start page prints them. No number means there is no saved run."""
    page = client.get("/admin/").content.decode()
    names = ("companies", "ready", "drafts", "qualified")
    found = {
        name: re.search(rf'data-count="{name}">(?:<a [^>]*>)?<b>(\d+)</b>', page) for name in names
    }
    return {name: int(match[1]) if match else None for name, match in found.items()}


def core(answer):
    """The fields that say which run is meant and what it counts."""
    return {name: answer[name] for name in ("id", "city", "persona", "state", *MISSING)}


def counts(answer):
    return {name: answer[name] for name in ("companies", "ready", "drafts", "qualified")}


def test_the_documented_answer(filled, admin_client):  # noqa: F811
    answer = admin_client.get(URL)
    assert answer.status_code == 200
    assert answer["Content-Type"] == "application/json"
    assert "no-store" in answer["Cache-Control"]
    whole = answer.json()
    names = {"user", "name", "sections", "logout_url", "may_see_campaigns", "campaigns", "engines"}
    assert set(whole) == names
    (campaign,) = whole["campaigns"]
    assert core(campaign) == {
        "id": filled.pk,
        "city": "Nürnberg",
        "persona": "HR",
        "state": "completed",
        "run_id": str(CampaignRun.objects.get().pk),
        "companies": 5,
        "ready": 3,
        "drafts": 18,
        "qualified": 0,
    }
    assert campaign["drafted"] == 3  # 18 messages, 6 for each.
    more = {"research", "saved_at", "synthetic", "notes", "employers", "forecast", "links"}
    more |= {"drafted", "not_ready", "listed"}
    assert (campaign["not_ready"], campaign["listed"]) == (2, 5)
    assert set(campaign) == set(core(campaign)) | more


def test_only_staff_can_read_it(filled, client):  # noqa: F811
    answer = client.get(URL)
    assert answer.status_code == 401 and set(answer.json()) == {"error"}
    client.force_login(User.objects.create_user("visitor"))
    answer = client.get(URL)
    assert answer.status_code == 403 and set(answer.json()) == {"error"}
    client.force_login(User.objects.create_user("former", is_staff=True, is_active=False))
    assert client.get(URL).status_code == 401


def test_it_shows_no_more_than_the_start_page(filled, client):  # noqa: F811
    clerk = User.objects.create_user("clerk", is_staff=True)
    client.force_login(clerk)
    whole = client.get(URL).json()
    assert (whole["campaigns"], whole["engines"], whole["may_see_campaigns"]) == ([], [], False)
    names = ("view_campaign", "view_scoreresult", "view_researchrank")
    clerk.user_permissions.set(Permission.objects.filter(codename__in=names))
    answer = ask(client)
    assert (answer["companies"], answer["drafts"]) == (5, None)
    assert counts(answer) == shown(client)
    clerk.user_permissions.add(Permission.objects.get(codename="view_draft"))
    assert ask(client)["drafts"] == 18


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_it_accepts_no_writing(filled, admin_user, method):  # noqa: F811
    browser = Client(enforce_csrf_checks=True)
    assert getattr(browser, method)(URL).status_code == 401
    browser.force_login(admin_user)
    before = stored()
    answer = getattr(browser, method)(URL)
    assert answer.status_code == 405 and answer["Allow"] == "GET, HEAD"
    assert stored() == before


def test_reading_changes_nothing(filled, admin_client):  # noqa: F811
    before = stored()
    first, second = admin_client.get(URL).json(), admin_client.get(URL).json()
    assert first == second and stored() == before
    Campaign.objects.update(persona="CFO")  # Nor does it make the run that is missing now.
    before = stored()
    assert ask(admin_client)["state"] == "no_saved_run"
    assert stored() == before


@pytest.mark.urls("inbound.urls")
def test_the_public_calculator_does_not_have_it(admin_client):
    assert admin_client.get(URL).status_code == 404


def test_page_and_api_agree_after_every_switch(filled, admin_client, settings):  # noqa: F811
    first = ask(admin_client)
    assert counts(first) == shown(admin_client)

    save_campaign(admin_client, filled, persona="CFO")
    missing = ask(admin_client)
    expected = {"id": filled.pk, "city": "Nürnberg", "persona": "CFO", "state": "no_saved_run"}
    assert core(missing) == expected | MISSING
    assert counts(missing) == shown(admin_client)
    _, run = refresh(admin_client, filled)
    cfo = ask(admin_client)
    assert (cfo["run_id"], cfo["companies"], cfo["drafts"]) == (str(run.pk), 5, 18)
    assert counts(cfo) == shown(admin_client)

    save_campaign(admin_client, filled, persona="HR")
    assert ask(admin_client) == first

    save_campaign(admin_client, filled, city="Bremen")
    assert ask(admin_client)["state"] == "no_saved_run"
    refresh(admin_client, filled)
    bremen = ask(admin_client)
    assert (bremen["city"], bremen["companies"], bremen["drafts"]) == ("Bremen", 3, 6)
    assert counts(bremen) == shown(admin_client)


def test_an_empty_run_is_not_a_missing_run(filled, admin_client):  # noqa: F811
    save_campaign(admin_client, filled, city="Hamburg")
    assert ask(admin_client)["state"] == "no_saved_run"
    _, run = refresh(admin_client, filled)
    empty = ask(admin_client)
    assert (empty["state"], empty["run_id"]) == ("completed", str(run.pk))
    assert counts(empty) == {"companies": 0, "ready": 0, "drafts": 0, "qualified": 0}
    assert counts(empty) == shown(admin_client)


def test_a_deleted_draft_leaves_both_counts(filled, admin_client):  # noqa: F811
    Draft.objects.all()[0].delete()
    assert ask(admin_client)["drafts"] == shown(admin_client)["drafts"] == 17


def test_the_panel_knows_where_to_ask(filled, admin_client):  # noqa: F811
    page = admin_client.get("/admin/").content.decode()
    assert f'data-api="{reverse("api-overview")}"' in page
    assert "planning/overview.js" in page


def test_companies_and_qualified_leads_count_a_company_once(scored, admin_client):  # noqa: F811
    assert scored([("a", {}), ("a", {}), ("b", {}), ("c", {"canteen": "yes"})])[:3] == [True] * 3
    answer = ask(admin_client)
    assert (answer["companies"], answer["qualified"]) == (3, 2)
    assert counts(answer) == shown(admin_client)


def test_campaigns_with_the_same_target_keep_their_own_runs(filled, admin_client):  # noqa: F811
    second = Campaign.objects.get()
    second.pk, second.version = None, "second"
    second.save()
    answers = {item["id"]: item for item in admin_client.get(URL).json()["campaigns"]}
    assert set(answers) == {filled.pk, second.pk}
    assert (answers[filled.pk]["state"], answers[filled.pk]["drafts"]) == ("completed", 18)
    assert answers[second.pk]["state"] == "no_saved_run"


def test_a_plain_scoring_run_keeps_the_last_research_order(filled, admin_client):  # noqa: F811
    later = run_campaign(filled, "research")
    answer = ask(admin_client)
    assert (answer["run_id"], answer["ready"]) == (str(later.pk), 3)
    assert counts(answer) == shown(admin_client)
