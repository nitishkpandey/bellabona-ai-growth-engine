"""Only a person releases an ad. The program never calls one approved."""

import pytest
from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.urls import reverse

from creative.models import CreativeRelease, CreativeVersion
from engines.creative_engine import copywriter
from engines.creative_engine.results import visible_content

pytestmark = pytest.mark.django_db
BRIEF = settings.BASE_DIR / "creative" / "briefs" / "launch.json"
PAGE = "admin:creative_creativeversion_changelist"


@pytest.fixture
def ad(config):
    creative = copywriter.read_batch(BRIEF, config["offer"]["cta"])[1][0]
    content = visible_content(creative, config)
    version = CreativeVersion(
        creative_id=creative.creative_id,
        variant_id="v1",
        **{k: content[k] for k in ("story", "persona", "format", "platform")},
        content=content,
        files={"a.png": "1"},
    )
    version.save()
    return version


def test_the_list_cannot_release_ads_without_opening_each_one(admin_client, ad):
    assert "Release" not in admin_client.get(reverse(PAGE)).content.decode()
    data = {"action": "release", "_selected_action": [ad.pk]}
    admin_client.post(reverse(PAGE), data, follow=True)
    assert not CreativeRelease.objects.exists()


def test_a_release_names_the_person_and_is_for_good(admin_client, admin_user, ad):
    assert "Needs review" in admin_client.get(reverse(PAGE)).content.decode()
    page = reverse("admin:creative_creativeversion_change", args=[ad.pk])
    assert ad.content["hook"] in admin_client.get(page).content.decode()
    done = CreativeRelease(version=ad, released_by=admin_user)
    done.save()
    with pytest.raises(ValidationError):
        CreativeRelease(version=ad, released_by=admin_user).save()
    assert "Released by" in admin_client.get(reverse(PAGE)).content.decode()
    with pytest.raises(ValidationError):
        done.delete()


def test_looking_is_not_a_right_to_release(client, ad):
    viewer = User.objects.create_user("viewer", is_staff=True)
    viewer.user_permissions.add(Permission.objects.get(codename="view_creativeversion"))
    client.force_login(viewer)
    address = reverse("api-release", args=[ad.pk])
    assert client.post(address, {"user": "viewer"}).status_code == 403
    assert not CreativeRelease.objects.exists()


def test_every_persona_of_the_first_email_also_has_an_ad_text():
    """The six personas come from the outreach texts, so none can be forgotten here."""
    from engines.outreach_engine.personalisation import COPY, load_copy

    assert set(load_copy(COPY)["questions"]) <= set(copywriter.load_settings("brand")["personas"])


@pytest.mark.parametrize("text", ["Top bewertet: 4,9 von 5", "Note 4 von 5 im Büro"])
def test_invented_ratings_are_refused(text, config):
    creative = copywriter.read_batch(BRIEF, config["offer"]["cta"])[1][0]
    from dataclasses import replace

    assert copywriter.check_copy(replace(creative, hook=text), config, set())
    # Whatever a rule may miss still reaches the person who releases the ad.
    assert text in copywriter.texts_without_source(replace(creative, hook=text))
