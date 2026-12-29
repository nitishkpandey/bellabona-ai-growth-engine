"""The settings of a campaign as a person sees them: plain words, euros and no version."""

from importlib import import_module

import pytest
from django.apps import apps
from django.urls import reverse
from django.utils import translation

from crm.models import Campaign, CampaignRun
from engines.lead_engine.verification import run_campaign
from planning.navigation import overview_url
from planning.overview import panel

AREA = {
    "region": "Hamburg",
    "source_city": "Hamburg",
    "source_region": "Hamburg",
    "candidate_source": "https://example.com/companies",
    "regional_extract": "https://example.com/map",
}


def change(campaign):
    return reverse("admin:crm_campaign_change", args=[campaign.pk])


def entries(page, language="en"):
    form = page.context["adminform"].form
    with translation.override(language):
        found = {name: form[name].value() for name in form.fields}
    return {name: value for name, value in found.items() if value is not None}


@pytest.mark.parametrize(("language", "lowest"), [("en", "7.90"), ("de", "7,90")])
def test_opening_and_saving_changes_nothing(admin_client, campaign, language, lowest):
    admin_client.cookies["lang"] = language
    before = campaign.as_settings()
    page = admin_client.get(change(campaign))
    given = entries(page, language)
    assert given["offer_min_cents"] == lowest
    assert given["industries"].startswith("technology, professional services")
    text = page.content.decode()
    assert f'value="{lowest}"' in text
    assert not [raw for raw in ("later_settings", "batch_size", "[&quot;", "-v2") if raw in text]
    answer = admin_client.post(change(campaign), given)
    assert (answer.status_code, answer["Location"]) == (302, overview_url(campaign.pk))
    assert Campaign.objects.get().as_settings() == before


def test_plain_entries_are_stored_as_the_programs_need_them(admin_client, campaign):
    given = entries(admin_client.get(change(campaign)))
    given |= {"persona": "CFO", "industries": "finance,  media ,", "offer_max_cents": "11.05"}
    assert admin_client.post(change(campaign), given).status_code == 302
    saved = Campaign.objects.get()
    assert (saved.persona, saved.industries, saved.offer_max_cents) == (
        "CFO",
        ["finance", "media"],
        1105,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [("persona", "Pilot"), ("offer_min_cents", "x"), ("offer_min_cents", "-1"), ("industries", "")],
)
def test_wrong_entries_are_refused_beside_the_field(admin_client, campaign, field, value):
    given = entries(admin_client.get(change(campaign))) | {field: value}
    page = admin_client.post(change(campaign), given)
    assert page.status_code == 200 and field in page.context["adminform"].form.errors


def test_a_new_campaign_needs_no_technical_settings(admin_client, campaign):
    add = reverse("admin:crm_campaign_add")
    given = entries(admin_client.get(add)) | {"city": "Hamburg", "persona": "CFO"}
    page = admin_client.post(add, given)  # The research of another city must not come along.
    assert set(page.context["adminform"].form.errors) == set(AREA)
    given |= AREA
    for name in ("hamburg-cfo", "hamburg-cfo-2"):
        assert admin_client.post(add, given).status_code == 302
        assert Campaign.objects.get(version=name).creative == campaign.creative


def test_an_old_version_number_goes_and_saved_runs_stay(campaign):
    run_campaign(campaign, "research")
    Campaign.objects.update(version="nuernberg-v2")
    before = CampaignRun.objects.values().get()
    drop = import_module("crm.migrations.0007_plain_campaign_names").drop_number
    for _ in range(2):
        drop(apps, None)
        assert Campaign.objects.get().version == "nuernberg"
    assert CampaignRun.objects.values().get() == before
    assert not panel(Campaign.objects.get())["changed"]  # Only its name is another one.
    Campaign.objects.update(min_employees_at_site=51)
    assert panel(Campaign.objects.get())["changed"]
    assert str(CampaignRun.objects.get()).startswith(f"{campaign}, ")


def test_the_page_greets_with_the_name_and_credits_the_account(admin_client, admin_user, campaign):
    frame = admin_client.get(reverse("api-overview")).json()
    assert (frame["user"], frame["name"]) == ("admin", "admin")
    admin_user.first_name = "Sample"
    admin_user.save()
    frame = admin_client.get(reverse("api-overview")).json()
    assert (frame["user"], frame["name"]) == ("admin", "Sample")
    assert "<span>Sample</span>" in admin_client.get(change(campaign)).content.decode()


def test_a_run_downloads_as_csv_only_with_the_right_to_see_contacts(
    admin_client, client, research, django_user_model
):
    from django.contrib.auth.models import Permission

    run = run_campaign(research, "research")
    url = reverse("api-run-export", args=[run.pk])
    answer = admin_client.get(url)
    assert answer["Content-Type"].startswith("text/csv")
    assert len(answer.content.decode().splitlines()) == 6
    assert client.get(url).status_code == 401
    person = django_user_model.objects.create_user("reader", password="x", is_staff=True)
    rights = ["view_campaignrun", "view_scoreresult"]
    person.user_permissions.set(Permission.objects.filter(codename__in=rights))
    client.force_login(person)
    assert client.get(url).status_code == 403
    links = client.get(reverse("api-run", args=[run.pk])).json()["run"]["links"]
    assert links["export"] is None


def test_a_long_city_name_still_makes_a_campaign(admin_client, campaign):
    add = reverse("admin:crm_campaign_add")
    given = entries(admin_client.get(add)) | {"city": "A" * 119, "persona": "CFO"} | AREA
    for _ in range(2):
        assert admin_client.post(add, given).status_code == 302
    assert Campaign.objects.filter(city="A" * 119).count() == 2
