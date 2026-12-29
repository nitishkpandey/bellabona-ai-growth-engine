"""Saved runs and employers for the dashboard: the same facts as the admin, for the same people."""

from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission, User
from django.test import Client
from django.urls import reverse

from crm.models import CampaignRun, Company, ScoreResult, Site
from tests.integration.test_campaign_api import stored
from tests.integration.test_dashboard import built  # noqa: F401
from tests.integration.test_launch_plan import scored  # noqa: F401
from tests.integration.test_operator_actions import filled, refresh, save_campaign  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

LIST = "/api/v1/leads/"


def addresses():
    result = ScoreResult.objects.order_by("rank").first()
    assert result
    return LIST, f"{LIST}{result.run_id}/", f"{LIST}{result.run_id}/{result.pk}/"


def employer(client, name):
    result = ScoreResult.objects.get(company_name=name)
    answer = client.get(f"{LIST}{result.run_id}/{result.pk}/")
    assert answer.status_code == 200 and "no-store" in answer["Cache-Control"]
    return answer.json()["employer"]


def test_the_list_shows_what_each_run_produced(filled, admin_client, settings):  # noqa: F811
    first = CampaignRun.objects.get()
    save_campaign(admin_client, filled, persona="CFO")
    refresh(admin_client, filled)
    answer = admin_client.get(LIST).json()
    cfo, hr = answer["runs"]
    assert (answer["total"], hr["id"]) == (2, str(first.pk))
    names = ("city", "persona", "companies", "ready", "qualified", "drafts", "approved")
    assert [hr[name] for name in names] == ["Nürnberg", "HR", 5, 3, 0, 18, 0]
    assert [cfo[name] for name in names] == ["Nürnberg", "CFO", 5, 3, 0, 18, 0]
    assert hr["synthetic"] is True and hr["ranked"] is True and hr["campaign"] == filled.pk


def test_a_run_lists_its_employers_in_research_order(filled, admin_client):  # noqa: F811
    answer = admin_client.get(addresses()[1]).json()
    rows = [(row["name"], row["state"]) for row in answer["employers"]]
    assert rows == [
        ("Example Ahorn Software GmbH", "ready"),
        # The campaign writes to HR. Birke has somebody there, Celesta only other roles.
        ("Example Birke Beratung GmbH", "ready"),
        ("Example Celesta Medien GmbH", "ready"),
        ("Example Distel Finanz AG", "incomplete"),
        ("Example Erle Pharma GmbH", "rejected"),
    ]
    assert answer["employers"][3]["missing"].startswith("site headcount")


def test_an_employer_has_evidence_reasons_and_missing_facts(built, filled, admin_client):  # noqa: F811
    ready = employer(admin_client, "Example Ahorn Software GmbH")
    assert (ready["state"], ready["qualified"], ready["score"]) == ("ready", False, 0)
    assert "Staff at this site is unknown" in ready["eligibility_reasons"][0]
    assert ready["missing"] == "on-site attendance; buyer authority"
    assert {factor["max"] for factor in ready["factors"]} == {10, 15, 20, 25}
    source = "https://example.com/example-ahorn/canteen"
    (canteen,) = [item for item in ready["evidence"] if item["source"] == source]
    assert (canteen["value"], canteen["confidence"]) == ("no", "reported")
    assert ready["drafts"] == 6
    (person,) = ready["contacts"]
    assert (person["role"], person["confirmed"]) == ("Personalleiterin", False)
    for address in ready["links"].values():
        assert admin_client.get(address).status_code == 200
    assert "site headcount" in employer(admin_client, "Example Distel Finanz AG")["missing"]


def test_an_office_without_a_place_in_the_order_comes_last(filled, admin_client):  # noqa: F811
    company = Company.objects.create(
        company_id="example-hand", name="Von Hand", data_class="research"
    )
    near = Site.objects.filter(city="Nürnberg").values("city", "search_city", "data_class")[0]
    Site.objects.create(site_id="example-hand", company=company, **near)
    refresh(admin_client, filled)
    newest = admin_client.get(LIST).json()["runs"][0]
    rows = admin_client.get(f"{LIST}{newest['id']}/").json()["employers"]
    assert [row["state"] for row in rows][-2:] == ["rejected", None]
    assert rows[0]["name"] == "Example Ahorn Software GmbH"


def test_a_source_that_is_no_web_address_is_not_a_link():
    from app.api.v1.leads import _evidence

    item = {"field": "site_staff", "value": "5", "scope": "site", "confidence": "reported"}
    assert _evidence({**item, "source_url": "javascript:alert(1)"})["source"] is None
    assert _evidence({**item, "source_url": ""})["source"] is None
    assert _evidence({**item, "source_url": "HTTPS://a.example"})["source"] == "HTTPS://a.example"


def test_only_staff_with_the_right_can_read_it(filled, client):  # noqa: F811
    runs, run, one = addresses()
    for address in (runs, run, one):
        assert client.get(address).status_code == 401
    client.force_login(User.objects.create_user("visitor"))
    assert client.get(runs).status_code == 403
    clerk = User.objects.create_user("clerk", is_staff=True)
    client.force_login(clerk)
    for address in (runs, run, one):
        assert client.get(address).status_code == 403
    clerk.user_permissions.add(Permission.objects.get(codename="view_campaignrun"))
    (only,) = client.get(runs).json()["runs"]
    hidden = ("companies", "ranked", "ready", "qualified", "drafts", "approved", "synthetic")
    assert {only[name] for name in hidden} == {None}
    assert client.get(run).status_code == client.get(one).status_code == 403
    clerk.user_permissions.add(Permission.objects.get(codename="view_scoreresult"))
    answer = client.get(one).json()["employer"]
    hidden = ("state", "missing", "research", "drafts", "contacts")
    assert {answer[name] for name in hidden} == {None}
    assert answer["links"]["drafts"] is None


def test_unknown_runs_and_employers_of_other_runs_are_not_found(filled, admin_client):  # noqa: F811
    _, run, one = addresses()
    result = one.rstrip("/").rsplit("/", 1)[1]
    assert admin_client.get(f"{LIST}{uuid4()}/").status_code == 404
    assert admin_client.get(f"{LIST}{uuid4()}/{result}/").status_code == 404
    assert admin_client.get(f"{run}999999/").status_code == 404


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_it_accepts_no_writing(filled, admin_user, method):  # noqa: F811
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(admin_user)
    before = stored()
    for address in addresses():
        assert getattr(browser, method)(address).status_code == 405
        browser.get(address)
    assert stored() == before


def test_a_run_without_a_research_order_says_so(scored, admin_client):  # noqa: F811
    scored([("a", {}), ("b", {})])
    runs, run, one = addresses()
    assert admin_client.get(runs).json()["runs"][0]["ranked"] is False
    assert [row["state"] for row in admin_client.get(run).json()["employers"]] == [None, None]
    assert admin_client.get(one).json()["employer"]["research"] is None


def test_reading_a_long_list_takes_a_fixed_number_of_queries(
    scored,  # noqa: F811
    admin_client,
    django_assert_max_num_queries,
):
    scored([(f"office-{number}", {}) for number in range(30)])
    for address in addresses():
        with django_assert_max_num_queries(12):
            assert admin_client.get(address).status_code == 200


@pytest.mark.urls("inbound.urls")
def test_the_public_calculator_does_not_have_it(admin_client):
    assert admin_client.get(LIST).status_code == 404


def test_the_pages_exist_for_staff_only(filled, admin_client, client, settings, tmp_path):  # noqa: F811
    settings.DASHBOARD_DIST = tmp_path
    (tmp_path / "index.html").write_text("<html><head></head></html>")
    for address in addresses():
        page = address.replace("/api/v1/", "/dashboard/")
        assert admin_client.get(page).status_code == 200
        assert client.get(page).url == f"{reverse('admin:login')}?next={page}"
