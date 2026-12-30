"""A simulated call can practise for a ranked employer. Nobody is called and no lead changes."""

import pytest
from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.urls import reverse

from crm.models import Campaign, DataClass, ScoreResult
from engines.outreach_engine import voice
from outreach.models import VoiceCall
from tests.integration.test_operator_actions import filled, refresh, save_campaign  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

READY, UNREADY = "Example Ahorn Software GmbH", "Example Distel Finanz AG"
CALLS = "/api/v1/voice/"


def result_of(name):
    return ScoreResult.objects.filter(company_name=name).latest("run__created_at")


def page_of(client, result):
    answer = client.get(f"/api/v1/leads/{result.run_id}/{result.pk}/")
    assert answer.status_code == 200
    return answer.json()["employer"]


def start(client, result, language="en"):
    address = reverse("admin:outreach_voicecall_simulate", args=[result.run.campaign_id])
    return client.post(address, {"language": language, "practises": result.pk})


def staff(client, *names):
    clerk = User.objects.create_user("clerk", is_staff=True)
    clerk.user_permissions.set(Permission.objects.filter(codename__in=names))
    client.force_login(clerk)


def test_a_call_starts_from_the_page_of_a_ready_employer(filled, admin_client):  # noqa: F811
    result = result_of(READY)
    practice = page_of(admin_client, result)["practice"]
    assert practice["start"] == reverse("admin:outreach_voicecall_simulate", args=[filled.pk])
    assert practice["calls"] == []
    talk = start(admin_client, result)
    call = VoiceCall.objects.get()
    assert talk["Location"] == reverse("admin:outreach_voicecall_talk", args=[call.pk])
    assert call.practises == result
    # The prospect stays invented, so nothing said in the call lands on the real company.
    assert call.site.company.data_class == DataClass.SYNTHETIC
    assert call.site_id != result.site_id
    assert result.company_name in admin_client.get(talk["Location"]).content.decode()


def test_the_result_is_shown_with_the_employer_and_changes_no_lead(filled, admin_client):  # noqa: F811
    result = result_of(READY)
    before = page_of(admin_client, result)
    start(admin_client, result)
    call = VoiceCall.objects.get()
    voice.answer_consent(call, True)
    call.refresh_from_db()
    voice.stop_call(call)
    after = page_of(admin_client, result)
    (shown,) = after["practice"]["calls"]
    call.refresh_from_db()
    assert (shown["id"], shown["outcome"]) == (call.pk, "Stopped by the user")
    assert shown["next_action"] == "None" and shown["summary"].startswith("SIMULATION")
    assert after.pop("practice") != before.pop("practice")
    assert after == before
    (listed,) = admin_client.get(CALLS).json()["calls"]
    assert listed["practises"]["name"] == READY
    assert listed["practises"]["url"] == reverse(
        "dashboard-employer", args=[result.run_id, result.pk]
    )


def test_the_call_keeps_the_persona_of_the_run(filled, admin_client):  # noqa: F811
    result = result_of(READY)
    save_campaign(admin_client, filled, persona="CFO")
    start(admin_client, result)
    assert VoiceCall.objects.get().settings["persona"] == "HR"


def test_a_later_run_still_shows_the_call(filled, admin_client):  # noqa: F811
    start(admin_client, result_of(READY))
    refresh(admin_client, filled)
    newest = result_of(READY)
    assert VoiceCall.objects.get().practises != newest
    assert len(page_of(admin_client, newest)["practice"]["calls"]) == 1


def test_an_employer_that_is_not_ready_has_no_call(filled, admin_client):  # noqa: F811
    result = result_of(UNREADY)
    assert page_of(admin_client, result)["practice"]["start"] is None
    start(admin_client, result)
    assert not VoiceCall.objects.exists()
    with pytest.raises(ValidationError):
        voice.create_call(filled, "Acme Office", practises=result)


@pytest.mark.parametrize("wrong", ["", "abc", "999999", "-1"])
def test_an_unknown_employer_starts_no_general_call(filled, admin_client, wrong):  # noqa: F811
    address = reverse("admin:outreach_voicecall_simulate", args=[filled.pk])
    assert admin_client.post(address, {"practises": wrong}).status_code == 404
    assert not VoiceCall.objects.exists()


def test_an_employer_of_another_campaign_is_refused(filled, admin_client):  # noqa: F811
    other = Campaign.objects.get(pk=filled.pk)
    other.pk, other.version = None, "another"
    other.save()
    address = reverse("admin:outreach_voicecall_simulate", args=[other.pk])
    answer = admin_client.post(address, {"practises": result_of(READY).pk})
    assert answer.status_code == 404 and not VoiceCall.objects.exists()


def test_the_employer_is_named_only_to_those_who_may_see_it(filled, client, admin_client):  # noqa: F811
    result = result_of(READY)
    start(admin_client, result)
    talk = reverse("admin:outreach_voicecall_talk", args=[VoiceCall.objects.get().pk])
    staff(client, "view_voicecall", "change_voicecall")
    assert client.get(CALLS).json()["calls"][0]["practises"] is None
    assert READY not in client.get(talk).content.decode()
    assert start(client, result).status_code == 403
    assert VoiceCall.objects.count() == 1


def test_the_older_list_does_not_tell_which_employer_a_call_is_for(filled, client, admin_client):  # noqa: F811
    result = result_of(READY)
    start(admin_client, result)
    listed = reverse("admin:outreach_voicecall_changelist") + f"?practises__id__exact={result.pk}"
    assert admin_client.get(listed).status_code == 200
    staff(client, "view_voicecall", "change_voicecall")
    assert client.get(listed).status_code == 400


def test_without_the_right_to_calls_the_employer_page_has_none(filled, client, admin_client):  # noqa: F811
    result = result_of(READY)
    start(admin_client, result)
    staff(client, "view_campaignrun", "view_scoreresult", "view_researchrank")
    assert page_of(client, result)["practice"] is None


def test_a_general_call_still_works(filled, admin_client):  # noqa: F811
    address = reverse("admin:outreach_voicecall_simulate", args=[filled.pk])
    assert admin_client.post(address, {"language": "de"}).status_code == 302
    assert VoiceCall.objects.get().practises is None
    assert admin_client.get(CALLS).json()["calls"][0]["practises"] is None
