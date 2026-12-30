"""Which ad brought which calculator request. It closes the loop from an ad to its requests."""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission, User
from django.utils import timezone

from creative.models import CreativeVersion
from engines.inbound_engine.lead_capture import keep_days, save_submission
from inbound.models import Lead
from tests.integration.test_operator_actions import filled  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

INBOUND, CREATIVES = "/api/v1/inbound/", "/api/v1/creatives/"


@pytest.fixture
def ads(filled):  # noqa: F811
    Lead.objects.all().delete()
    return list(CreativeVersion.objects.all())


def ask_from(creative_id="") -> Lead:
    return save_submission(
        {
            "submission_key": uuid.uuid4().hex,
            "name": "Erika Beispiel",
            "company": "Example GmbH",
            "email": "erika@example.com",
            "headcount": 80,
            "creative_id": creative_id,
        }
    )


def test_requests_are_counted_for_each_ad(ads, admin_client):
    first, second = ads[:2]
    for creative_id in (second.creative_id, first.creative_id, second.creative_id, "", "OLD-1"):
        ask_from(creative_id)
    rows = admin_client.get(INBOUND).json()["ads"]
    assert [(r["creative_id"], r["requests"]) for r in rows] == [
        (second.creative_id, 2),
        ("", 1),
        *sorted([(first.creative_id, 1), ("OLD-1", 1)]),
    ]
    found = {r["creative_id"]: r["ad"] for r in rows}
    assert found[second.creative_id]["id"] == second.pk
    assert found[""] is None and found["OLD-1"] is None
    listed = {ad["id"]: ad["requests"] for ad in admin_client.get(CREATIVES).json()["creatives"]}
    assert (listed[first.pk], listed[second.pk]) == (1, 2)
    assert sum(listed.values()) == 3


def test_an_expired_or_deleted_request_no_longer_counts(ads, admin_client):
    old, gone, kept = (ask_from(ads[0].creative_id) for _ in range(3))
    Lead.objects.filter(pk=old.pk).update(
        created_at=timezone.now() - timedelta(days=keep_days() + 1)
    )
    gone.delete()
    (row,) = admin_client.get(INBOUND).json()["ads"]
    assert row["requests"] == 1
    assert kept.pk == Lead.objects.get().pk


def test_nobody_sees_more_than_their_rights(ads, client):
    ask_from(ads[0].creative_id)
    clerk = User.objects.create_user("clerk", is_staff=True)
    clerk.user_permissions.set(Permission.objects.filter(codename="view_lead"))
    client.force_login(clerk)
    (row,) = client.get(INBOUND).json()["ads"]
    assert (row["requests"], row["ad"]) == (1, None)
    assert client.get(INBOUND).json()["may_see_ads"] is False
    clerk.user_permissions.set(Permission.objects.filter(codename="view_creativeversion"))
    assert {ad["requests"] for ad in client.get(CREATIVES).json()["creatives"]} == {None}
