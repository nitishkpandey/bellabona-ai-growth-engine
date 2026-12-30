"""A corrected ad gets a new ID and names the one it replaces. The earlier one stays on record."""

import json

import pytest
from django.contrib.auth import get_user_model

from creative.models import CreativeRelease, CreativeVersion
from engines.creative_engine.copywriter import BriefProblem, read_batch
from tests.integration.test_operator_actions import filled  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

LIST = "/api/v1/creatives/"
OLD, NEW = "TEST-HR-1", "TEST-HR-1B"


@pytest.fixture
def corrected(filled, settings, tmp_path, run_command):  # noqa: F811
    """The first ad once more, with another hook and a new ID."""
    data = json.loads((settings.TEST_DATA_DIR / "ads.json").read_text(encoding="utf-8"))
    story = next(s for s in data["stories"] if s["creatives"][0]["creative_id"] == OLD)
    story["hook"] = "Der Obstkorb steht schon in vielen Stellenanzeigen."
    story["creatives"] = [{**story["creatives"][0], "creative_id": NEW, "replaces": OLD}]
    brief = tmp_path / "corrected.json"
    brief.write_text(json.dumps({"batch": "corrected", "stories": [story]}), encoding="utf-8")
    run_command("make_creatives", brief, output="corrected")
    run_command("register_creatives", "corrected")
    return brief


def ad(name):
    return CreativeVersion.objects.get(creative_id=name)


def test_the_dashboard_shows_the_corrected_ad_in_place_of_the_earlier_one(corrected, admin_client):
    shown = {item["creative_id"]: item for item in admin_client.get(LIST).json()["creatives"]}
    assert set(shown) == {NEW, "TEST-HR-2", "TEST-HR-3", "TEST-HR-4"}
    assert "vielen" in shown[NEW]["hook"]
    text = json.dumps(admin_client.get("/api/v1/overview/").json())
    assert '"Ads"' in text and CreativeVersion.current().count() == 4


def test_the_earlier_ad_its_results_and_its_files_stay(corrected, admin_client):
    earlier = ad(OLD)
    assert ad(NEW).replaces == earlier and "vielen" not in earlier.content["hook"]
    answer = admin_client.get(f"{LIST}{earlier.pk}/").json()
    assert answer["creative"]["results"] and not answer["creative"]["missing_files"]
    assert "replaces" not in ad(NEW).content


def test_a_replaced_ad_can_no_longer_be_released(corrected, admin_client):
    user = get_user_model().objects.get(is_superuser=True).get_username()
    assert admin_client.get(f"{LIST}{ad(OLD).pk}/").json()["may_release"] is False
    answer = admin_client.post(f"{LIST}{ad(OLD).pk}/release/", {"user": user})
    assert answer.status_code == 409 and not CreativeRelease.objects.exists()
    assert admin_client.post(f"{LIST}{ad(NEW).pk}/release/", {"user": user}).status_code == 200


def test_a_repeated_registration_changes_nothing(corrected, run_command):
    before = list(CreativeVersion.objects.values())
    assert "0 ads registered, 1 already known" in run_command("register_creatives", "corrected")
    assert list(CreativeVersion.objects.values()) == before


def test_an_ad_cannot_replace_itself(corrected):
    data = json.loads(corrected.read_text(encoding="utf-8"))
    data["stories"][0]["creatives"][0]["replaces"] = NEW
    corrected.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BriefProblem, match="replaces"):
        read_batch(corrected, "Demo buchen")
