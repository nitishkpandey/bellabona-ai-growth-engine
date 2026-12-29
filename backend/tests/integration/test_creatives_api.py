"""The ads for the dashboard, and the release of exactly one of them. Nothing is published."""

import pytest
from django.contrib.auth.models import Permission, User
from django.test import Client
from django.urls import reverse

from creative.models import CreativeRelease, CreativeVersion, PerformanceResult
from engines.creative_engine import copywriter
from tests.integration.test_campaign_api import stored
from tests.integration.test_operator_actions import filled  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

LIST = "/api/v1/creatives/"


def ad(name="TEST-HR-2"):
    return CreativeVersion.objects.get(creative_id=name)


def page(version):
    return f"{LIST}{version.pk}/"


def release(client, version, user="admin"):
    return client.post(f"{page(version)}release/", {"user": user})


def clerk_with(client, *names):
    clerk = User.objects.create_user("clerk", is_staff=True)
    clerk.user_permissions.set(Permission.objects.filter(codename__in=names))
    client.force_login(clerk)
    return clerk


def test_the_list_shows_every_ad_with_its_picture(filled, admin_client):  # noqa: F811
    answer = admin_client.get(LIST).json()
    assert [item["creative_id"] for item in answer["creatives"]] == [
        f"TEST-HR-{number}" for number in (1, 2, 3, 4)
    ]
    first = answer["creatives"][0]
    assert (first["persona"], first["format"], first["platform"]) == ("HR", "static", "meta")
    assert first["hook"] == ad("TEST-HR-1").content["hook"]
    assert first["released"] is None
    assert first["pictures"] == [
        reverse("admin:creative_creativeversion_file", args=[first["id"], "static.png"])
    ]
    assert admin_client.get(first["pictures"][0]).status_code == 200


def test_an_ad_shows_its_brief_and_only_its_own_recommendation(filled, admin_client):  # noqa: F811
    for version in CreativeVersion.objects.all():
        answer = admin_client.get(page(version))
        shown = answer.json()["creative"]
        assert shown["variant_id"] == version.variant_id
        brief = {row["name"]: row["texts"] for row in shown["brief"]}
        assert brief["hook"] == [version.content["hook"]] and "words" not in brief
        assert version.content["words"]["persona"] in shown["texts_to_check"]
        (result,) = shown["results"]
        own = PerformanceResult.objects.get(version=version)
        assert (result["impressions"], result["clicks"]) == (own.impressions, own.clicks)
        assert result["simulated"] is True and "SIMULATED" in result["note"]
        best = version.creative_id == "TEST-HR-1"
        assert (result["recommendation"] == "Promising") == best
        others = CreativeVersion.objects.exclude(pk=version.pk)
        assert not any(other.variant_id in answer.content.decode() for other in others)


def test_only_the_selected_ad_is_released_once(filled, admin_client, admin_user):  # noqa: F811
    version = ad()
    assert release(admin_client, version).status_code == 200
    done = CreativeRelease.objects.get()
    assert (done.version, done.released_by) == (version, admin_user)
    shown = admin_client.get(page(version)).json()
    assert shown["creative"]["released"]["by"] == "admin" and shown["may_release"] is False
    listed = admin_client.get(LIST).json()["creatives"]
    assert [item["creative_id"] for item in listed if item["released"]] == ["TEST-HR-2"]
    assert release(admin_client, version).status_code == 409
    assert CreativeRelease.objects.get() == done


def test_a_release_needs_the_token_the_rights_and_the_same_account(filled, client, admin_user):  # noqa: F811
    version = ad()
    assert release(client, version).status_code == 401
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(admin_user)
    assert release(strict, version).status_code == 403
    clerk = clerk_with(client, "view_creativeversion")
    assert client.get(page(version)).json()["may_release"] is False
    assert release(client, version, "clerk").status_code == 403
    clerk.user_permissions.set(Permission.objects.filter(codename="add_creativerelease"))
    assert release(client, version, "clerk").status_code == 403
    client.force_login(admin_user)
    assert release(client, version, "clerk").status_code == 409
    assert not CreativeRelease.objects.exists()
    assert client.get(f"{page(version)}release/").status_code == 405


def test_results_need_their_own_right(filled, client):  # noqa: F811
    clerk = clerk_with(client, "view_creativeversion")
    assert client.get(page(ad())).json()["creative"]["results"] is None
    clerk.user_permissions.add(Permission.objects.get(codename="view_performanceresult"))
    assert client.get(page(ad())).json()["creative"]["results"]


def test_a_variant_shows_what_was_changed_and_why(filled, admin_client):  # noqa: F811
    first = ad("TEST-HR-4")
    variant = CreativeVersion(
        creative_id="TEST-HR-4b",
        variant_id="v2",
        parent=first,
        experiment={"variable": "hook", "reason": "Weak click rate"},
        **{name: getattr(first, name) for name in ("story", "persona", "format", "platform")},
        content=first.content,
        files={"1.png": "x", "2.png": "x", "film.mp4": "x"},
    )
    variant.save()
    shown = admin_client.get(page(variant)).json()["creative"]
    assert shown["parent"] == {"id": first.pk, "creative_id": "TEST-HR-4"}
    assert {"name": "reason", "texts": ["Weak click rate"]} in shown["experiment"]
    brief = {row["name"]: row["texts"] for row in shown["brief"]}
    # What is only drawn is not repeated in the brief, but a person still has to read it.
    assert "wishes" not in brief
    assert set(first.content["scene"]["wishes"]) <= set(shown["texts_to_check"])
    assert brief["facts"] == first.content["words"]["facts"]
    listed = admin_client.get(LIST).json()["creatives"][-1]
    assert len(listed["pictures"]) == 2


def test_the_texts_are_those_of_the_picture(filled, admin_client, monkeypatch):  # noqa: F811
    """Not those of settings that somebody has changed since, and with the price filled in."""
    version = ad("TEST-HR-4")
    before = admin_client.get(page(version)).json()["creative"]["texts_to_check"]
    words = version.content["words"]
    assert before == [words["hook"], *words["wishes"], words["answer"], words["persona"]]
    now = copywriter.load_settings

    def changed(name):
        settings = now(name)
        return {**settings, "personas": {"HR": "Neuer Satz"}} if name == "brand" else settings

    monkeypatch.setattr(copywriter, "load_settings", changed)
    assert admin_client.get(page(version)).json()["creative"]["texts_to_check"] == before


def test_a_file_that_changed_is_not_shown_as_the_ad(filled, admin_client, settings):  # noqa: F811
    folder = settings.VAR_DIR / "creatives" / "launch-1" / "approved" / "TEST-HR-2"
    (folder / "static.png").write_bytes(b"changed")
    shown = admin_client.get(page(ad())).json()["creative"]
    assert (shown["pictures"], shown["videos"], shown["missing_files"]) == ([], [], True)
    assert admin_client.get(page(ad())).json()["may_release"] is False
    assert release(admin_client, ad()).status_code == 409  # Nobody can have read it here.
    assert not CreativeRelease.objects.exists()


@pytest.mark.parametrize("address", [LIST, "one"])
def test_reading_needs_the_right_and_changes_nothing(filled, client, admin_client, address):  # noqa: F811
    address = page(ad()) if address == "one" else address
    assert client.get(address).status_code == 401
    clerk_with(client, "view_campaign")
    assert client.get(address).status_code == 403
    before = stored()
    for method in ("post", "put", "patch", "delete"):
        assert getattr(admin_client, method)(address).status_code == 405
    assert admin_client.get(address).status_code == 200
    assert stored() == before


def test_an_unknown_ad_is_not_found(filled, admin_client):  # noqa: F811
    assert admin_client.get(f"{LIST}999999/").status_code == 404
    assert admin_client.post(f"{LIST}999999/release/", {"user": "admin"}).status_code == 404


@pytest.mark.urls("inbound.urls")
def test_the_public_calculator_does_not_have_it(admin_client):
    assert admin_client.get(LIST).status_code == 404


def test_an_ad_links_to_the_same_ad_in_the_other_language(filled, admin_client):  # noqa: F811
    german = ad("TEST-HR-1")
    content = {**german.content, "language": "en"}
    names = ("story", "persona", "format", "platform", "files")
    english, wrong = (
        CreativeVersion.objects.create(
            creative_id=name,
            variant_id=name,
            content=words,
            **{key: getattr(german, key) for key in names},
        )
        for name, words in (("TEST-HR-1-EN", content), ("TEST-HR-2-EN", german.content))
    )

    def translation(version):
        return admin_client.get(page(version)).json()["creative"]["translation"]

    assert translation(german) == {"id": english.pk, "language": "en"}
    assert translation(english) == {"id": german.pk, "language": "de"}
    assert translation(ad("TEST-HR-2")) is None and translation(wrong) is None
    listed = {
        row["creative_id"]: row["language"] for row in admin_client.get(LIST).json()["creatives"]
    }
    assert listed["TEST-HR-1-EN"] == "en" and listed["TEST-HR-1"] == "de"
