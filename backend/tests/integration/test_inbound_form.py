"""The local request form: one private lead and one internal task per submission."""

import re

import pytest
from django.db import DatabaseError
from django.test import Client
from django.urls import reverse

from crm.models import Company, Contact, Site
from crm.safety import external_action
from engines.lead_engine.export import run_to_csv
from engines.lead_engine.verification import run_campaign
from inbound.models import FollowUpTask, Lead

form_site = pytest.mark.urls("inbound.urls")
pytestmark = pytest.mark.django_db


@pytest.fixture
def entry():
    def make(**changes):
        return {
            "submission_key": "sample-01",
            "name": "Erika Beispiel",
            "company": "Musterwerk Test GmbH",
            "email": "erika@example.com",
            "headcount": "120",
            "creative_id": "",
            **changes,
        }

    return make


def counts():
    return Lead.objects.count(), FollowUpTask.objects.count()


@form_site
def test_page_is_labelled_as_a_test_and_gets_a_fresh_key(client):
    pages = [client.get("/").content.decode() for _ in range(2)]
    assert "Test" in pages[0]
    assert "csrfmiddlewaretoken" in pages[0]
    keys = [re.search(r'name="submission_key" value="([^"]+)"', p).group(1) for p in pages]
    assert keys[0] != keys[1]
    assert len(keys[0]) >= 32


@form_site
def test_acceptance_a10_duplicate_retry_creates_one_lead_and_task(client, entry, cases):
    case = cases["A10"]
    for key in case["input"]["submission_ids"]:
        response = client.post("/", entry(submission_key=key))
        assert (response.status_code, response["Location"]) == (302, "/danke/")
    expected = case["expected"]
    assert counts() == (expected["lead_count"], expected["internal_task_count"])
    assert (
        external_action(approved=True, requested_mode="live").external_actions
        == expected["external_actions"]
    )


@form_site
def test_acceptance_a23_creative_is_attributed_once(client, entry, cases):
    case = cases["A23"]
    creative = case["input"]["creative_id"]
    page = client.get("/", {"creative_id": creative}).content.decode()
    assert f'name="creative_id" value="{creative}"' in page
    for key in case["input"]["submission_ids"]:
        client.post("/", entry(submission_key=key, creative_id=creative))
    expected = case["expected"]
    assert Lead.objects.get().creative_id == expected["saved_creative_id"]
    assert counts() == (expected["lead_count"], expected["internal_task_count"])


@form_site
@pytest.mark.parametrize(
    "changes",
    [
        {"email": "not-an-email"},
        {"email": "a@example.com\nBcc: b@example.com"},
        {"headcount": "0"},
        {"headcount": "-5"},
        {"headcount": "12.5"},
        {"headcount": ""},
        {"headcount": "99999999999999999999"},
        {"name": "  "},
        {"company": ""},
        {"creative_id": "<script>"},
        {"submission_key": ""},
        {"submission_key": "x" * 65},
    ],
)
def test_invalid_input_saves_nothing(changes, client, entry):
    response = client.post("/", entry(**changes))
    assert response.status_code == 400
    assert counts() == (0, 0)


@form_site
def test_valid_boundary_and_escaping(client, entry):
    assert client.post("/", entry(headcount="1")).status_code == 302
    page = client.post("/", entry(name="<b>x</b>", headcount="0")).content.decode()
    assert "<b>x</b>" not in page


@form_site
def test_reused_key_with_other_details_is_not_swallowed(client, entry):
    client.post("/", entry())
    response = client.post("/", entry(company="Andere GmbH"))
    assert response.status_code == 409
    assert "Musterwerk" not in response.content.decode()
    assert counts() == (1, 1)
    assert Lead.objects.get().company == "Musterwerk Test GmbH"


@form_site
def test_failing_task_rolls_back_the_lead_and_a_retry_works(client, entry, monkeypatch):
    def fail(*args, **kwargs):
        raise DatabaseError("simulated")

    with monkeypatch.context() as patch:
        patch.setattr(FollowUpTask, "save", fail)
        client.raise_request_exception = False
        assert client.post("/", entry()).status_code == 500
    assert counts() == (0, 0)
    assert client.post("/", entry()).status_code == 302
    assert counts() == (1, 1)


@form_site
def test_csrf_is_enforced(entry):
    assert Client(enforce_csrf_checks=True).post("/", entry()).status_code == 403
    assert counts() == (0, 0)


@form_site
def test_form_site_exposes_no_crm(client):
    assert client.get("/admin/").status_code == 404
    assert client.get("/admin/inbound/lead/").status_code == 404


def test_form_settings_serve_only_the_form(tmp_path):
    import os
    import subprocess
    import sys

    from django.conf import settings

    code = (
        "import django; django.setup(); from django.conf import settings as s;"
        "print(s.ROOT_URLCONF, s.DEBUG, s.ALLOWED_HOSTS)"
    )
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.form_settings"}
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True
    )
    assert done.stdout.strip() == "inbound.urls False ['127.0.0.1', 'localhost']", done.stderr


@pytest.mark.parametrize("name", ["lead", "followuptask"])
def test_crm_shows_records_to_staff_only(name, client, admin_client, entry):
    from engines.inbound_engine.lead_capture import save_submission

    values = {**entry(), "headcount": 120}
    save_submission(values)
    url = reverse(f"admin:inbound_{name}_changelist")
    denied = Client().get(url)
    assert (denied.status_code, "/admin/login/" in denied["Location"]) == (302, True)
    assert "Musterwerk Test GmbH" in admin_client.get(url).content.decode()


def test_leads_stay_out_of_research_scoring_and_exports(research, entry):
    from engines.inbound_engine.lead_capture import save_submission

    before = (Company.objects.count(), Site.objects.count(), Contact.objects.count())
    save_submission({**entry(), "headcount": 120})
    run = run_campaign(research, "research")
    assert run.results.count() == 5
    assert run.results.filter(qualified=True).count() == 0
    assert "Musterwerk" not in run_to_csv(run)
    assert "erika@example.com" not in run_to_csv(run)
    assert (Company.objects.count(), Site.objects.count(), Contact.objects.count()) == before
