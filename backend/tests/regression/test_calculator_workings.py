"""Cross-check the printed calculations and request boundary."""

import pytest
from django.test import Client

from inbound.forms import SETTINGS
from inbound.models import FollowUpTask, Lead

pytestmark = [pytest.mark.django_db, pytest.mark.urls("inbound.urls")]


@pytest.mark.parametrize("url", ["/", "/bericht/"])
def test_fractional_meals_are_visible_in_workings(client, url):
    data = dict(
        SETTINGS["examples"],
        headcount="33",
        attendance="33,3",
        participation="33,3",
        working_days="21",
        delivery_per_meal="3,33",
    )
    page = client.get(url, data).content.decode()
    assert "3,659337 Essen" in page
    assert "76,846077 × 3,33" in page
    assert "255,90" in page


def test_equal_fixed_costs_tie_at_zero_meals(client):
    data = dict(SETTINGS["examples"], participation="0")
    page = client.get("/bericht/", data).content.decode()
    assert "Bei 0 Essen sind beide gleich teuer" in page


def test_private_submission_retries_and_csrf():
    client = Client(enforce_csrf_checks=True)
    response = client.get("/", {**SETTINGS["examples"], "creative_id": "TEST-5"})
    data = dict(
        response.context["form"].initial,
        company="Test",
        name="Test User",
        email="sample@example.org",
    )
    assert client.post("/", data).status_code == 403
    assert not Lead.objects.exists()
    data["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
    for _ in range(2):
        assert client.post("/", data).status_code == 302
    assert FollowUpTask.objects.get().lead == Lead.objects.get(creative_id="TEST-5")
    assert client.get("/admin/").status_code == 404
