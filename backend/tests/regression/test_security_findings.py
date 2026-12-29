"""Defects found in the security review. Each test failed before its fix."""

import logging
import stat

import pytest
from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.urls import reverse

from crm.models import CampaignRun, Contact
from engines.lead_engine.verification import run_campaign


@pytest.mark.parametrize(
    "hidden", [{"mode": "live"}, {"min_employees_at_site": 1}, {"weights": {"buyer": 100}}, []]
)
def test_later_settings_cannot_override_validated_ones(hidden, campaign):
    campaign.later_settings = hidden
    with pytest.raises(ValidationError):
        campaign.save()
    type(campaign).objects.filter(pk=campaign.pk).update(later_settings=hidden)
    with pytest.raises(ValidationError):
        run_campaign(campaign, "research")
    assert CampaignRun.objects.count() == 0


def test_deleting_a_contact_leaves_no_name_in_the_admin_log(admin_client, research):
    contact = Contact.objects.first()
    url = reverse("admin:crm_contact_delete", args=[contact.pk])
    assert admin_client.post(url, {"post": "yes"}).status_code == 302
    entry = LogEntry.objects.get()
    assert contact.name not in entry.object_repr + entry.change_message
    assert not Contact.objects.filter(pk=contact.pk).exists()


RIGHTS = {"view_campaignrun", "view_scoreresult", "view_contact"}


@pytest.mark.parametrize("missing", [None, *sorted(RIGHTS)])
def test_both_exports_need_the_same_three_permissions(client, research, missing):
    """The file names companies, their scores and a contact, so each right is needed."""
    run = run_campaign(research, "research")
    user = get_user_model().objects.create_user("limited", password="x-long-pass", is_staff=True)
    # Changing a run includes seeing it in the admin, but not in this file.
    given = {*RIGHTS, "change_campaignrun"} - {missing}
    user.user_permissions.set(Permission.objects.filter(codename__in=given))
    client.force_login(user)
    listed = reverse("admin:crm_campaignrun_changelist")
    data = {"action": "export_csv", "_selected_action": [run.pk]}
    answers = {
        "admin": client.post(listed, data, follow=True),
        "dashboard": client.get(reverse("api-run-export", args=[run.pk])),
    }
    names = [*Contact.objects.values_list("name", flat=True)]
    names += run.results.values_list("site_ref", flat=True)
    for place, answer in answers.items():
        text = answer.content.decode()
        if missing:
            assert "text/csv" not in answer["Content-Type"], place
            assert not [name for name in names if name in text], place
        else:
            assert answer.status_code == 200 and "text/csv" in answer["Content-Type"], place
            assert all(site in text for site in run.results.values_list("site_ref", flat=True))
    assert answers["dashboard"].status_code == (403 if missing else 200)
    if missing != "view_campaignrun":  # Neither page offers what it would refuse.
        assert ("export_csv" in client.get(listed).content.decode()) == (not missing)
        (row,) = client.get("/api/v1/leads/").json()["runs"]
        assert bool(row["links"]["export"]) == (not missing)


def test_export_file_is_private_to_the_owner(research, run_command, tmp_path):
    run_campaign(research, "research")
    path = tmp_path / "ranked.csv"
    path.write_text("old")
    path.chmod(0o644)
    run_command("export_run", output=str(path))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "datev-pa" in path.read_text(encoding="utf-8")


def test_logs_and_exports_hold_no_secret_or_personal_name(research, run_command, caplog):
    with caplog.at_level(logging.DEBUG):
        run = run_campaign(research, "research")
        exported = run_command("export_run")
    assert str(run.pk) in caplog.text
    assert settings.SECRET_KEY not in caplog.text + exported
    for name in Contact.objects.values_list("name", flat=True):
        assert name not in caplog.text
