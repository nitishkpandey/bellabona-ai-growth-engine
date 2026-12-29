"""Calculator requests and their follow-up for the dashboard. The public page has none of it."""

from datetime import timedelta

import pytest
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.test import Client
from django.utils import timezone

from engines.inbound_engine.lead_capture import keep_days, save_submission
from inbound.models import FollowUpTask, Lead
from tests.integration.test_campaign_api import stored

pytestmark = pytest.mark.django_db
LIST = "/api/v1/inbound/"


@pytest.fixture
def lead():
    return save_submission(
        {
            "submission_key": "key-1",
            "name": "Test Person",
            "company": "Testfirma",
            "email": "test@example.com",
            "headcount": 120,
            "creative_id": "DEMO-HR-2",
        }
    )


def follow_up(client, task, status="done", user="admin"):
    return client.post(f"{LIST}tasks/{task.pk}/", {"status": status, "user": user})


def clerk_with(client, *names):
    clerk = User.objects.create_user("clerk", is_staff=True)
    clerk.user_permissions.set(Permission.objects.filter(codename__in=names))
    client.force_login(clerk)
    return clerk


def test_a_request_comes_with_its_ad_and_its_one_follow_up(lead, admin_client, settings):
    settings.FORM_URL = "http://127.0.0.1:8001/"
    answer = admin_client.get(LIST).json()
    (shown,) = answer["requests"]
    assert (shown["company"], shown["name"], shown["email"], shown["headcount"]) == (
        "Testfirma",
        "Test Person",
        "test@example.com",
        120,
    )
    assert shown["creative_id"] == "DEMO-HR-2"
    assert shown["task"] == {"id": lead.task.pk, "title": lead.task.title, "status": "open"}
    due = timezone.localdate(lead.created_at) + timedelta(days=keep_days())
    assert shown["delete_on"] == due.isoformat()
    assert answer["calculator_url"] == "http://127.0.0.1:8001/"
    assert admin_client.get(shown["record"]).status_code == 200


def test_a_request_past_its_date_is_deleted_and_never_shown(lead, admin_client):
    """As when the list in the admin opens, because staff may never open that one."""
    old = timezone.now() - timedelta(days=keep_days() + 1)
    Lead.objects.filter(pk=lead.pk).update(created_at=old)
    assert follow_up(admin_client, lead.task).status_code == 404
    assert admin_client.get(LIST).json()["requests"] == []
    assert not Lead.objects.exists() and not FollowUpTask.objects.exists()


def test_a_follow_up_is_done_and_opened_again(lead, admin_client, admin_user):
    for status in ("done", "open"):
        assert follow_up(admin_client, lead.task, status).status_code == 200
        (shown,) = admin_client.get(LIST).json()["requests"]
        assert shown["task"]["status"] == status
    assert FollowUpTask.objects.count() == 1
    entries = LogEntry.objects.all()
    assert entries.count() == 2 and all(entry.user == admin_user for entry in entries)
    assert not any("Testfirma" in f"{e.object_repr}{e.change_message}" for e in entries)
    assert follow_up(admin_client, lead.task, "sent").status_code == 400


def test_a_follow_up_needs_the_token_the_rights_and_the_same_account(lead, client, admin_user):
    assert follow_up(client, lead.task).status_code == 401
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(admin_user)
    assert follow_up(strict, lead.task).status_code == 403
    clerk = clerk_with(client, "view_lead", "view_followuptask")
    assert client.get(LIST).json()["may_follow_up"] is False
    assert follow_up(client, lead.task, user="clerk").status_code == 403
    clerk.user_permissions.set(Permission.objects.filter(codename="change_followuptask"))
    assert follow_up(client, lead.task, user="clerk").status_code == 403
    client.force_login(admin_user)
    assert follow_up(client, lead.task, user="clerk").status_code == 409
    lead.task.refresh_from_db()
    assert lead.task.status == "open"


def test_tasks_need_their_own_right(lead, client):
    clerk_with(client, "view_lead")
    (shown,) = client.get(LIST).json()["requests"]
    assert shown["company"] == "Testfirma" and shown["task"] is None
    assert client.get(LIST).json()["may_see_tasks"] is False


def test_a_deleted_follow_up_is_not_called_a_missing_right(lead, admin_client):
    lead.task.delete()
    answer = admin_client.get(LIST).json()
    assert answer["may_see_tasks"] is True and answer["requests"][0]["task"] is None


def test_the_newest_requests_come_first_and_all_are_counted(lead, admin_client):
    first = {"name": "Test Person", "email": "test@example.com", "headcount": 5}
    for number in range(100):
        save_submission({**first, "submission_key": f"n{number}", "company": f"Firma {number}"})
    answer = admin_client.get(LIST).json()
    assert (answer["total"], len(answer["requests"])) == (101, 100)
    assert answer["requests"][0]["company"] == "Firma 99"
    assert "Testfirma" not in [item["company"] for item in answer["requests"]]


def test_reading_needs_the_right_and_changes_nothing(lead, client, admin_client):
    assert client.get(LIST).status_code == 401
    clerk_with(client, "view_campaign")
    assert client.get(LIST).status_code == 403
    before = stored()
    for method in ("post", "put", "patch", "delete"):
        assert getattr(admin_client, method)(LIST).status_code == 405
    assert admin_client.get(LIST).status_code == 200
    assert stored() == before
    assert follow_up(admin_client, FollowUpTask(pk=999)).status_code == 404


@pytest.mark.urls("inbound.urls")
def test_the_public_calculator_does_not_have_it(admin_client):
    assert admin_client.get(LIST).status_code == 404
    assert admin_client.post(f"{LIST}tasks/1/").status_code == 404
