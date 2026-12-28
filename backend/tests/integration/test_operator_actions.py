"""What an operator can do on the start page and the pages behind it. All records are invented."""

import json

import pytest
from django.contrib.auth.models import Permission, User
from django.core.management import CommandError
from django.urls import reverse

from creative.models import CreativeVersion, PerformanceResult
from crm.models import Campaign, CampaignRun, Company, Evidence, Site
from discovery.models import ResearchRank
from engines.lead_engine.verification import run_campaign
from inbound.models import Lead
from outreach.models import Draft, VoiceCall
from planning.management.commands import load_demo
from planning.refresh import refresh as refresh_directly
from tests.integration.test_voice_page import speech_tools  # noqa: F401


@pytest.fixture
def demo(db, settings, tmp_path, run_command, speech_tools):  # noqa: F811
    settings.VAR_DIR = tmp_path
    run_command("load_demo")
    return Campaign.objects.get()


def refresh(client, campaign):
    page = client.post(reverse("admin:campaign_refresh", args=[campaign.pk]), follow=True)
    return page.content.decode(), CampaignRun.objects.latest("created_at")


def save_campaign(client, campaign, **changes):
    page = reverse("admin:crm_campaign_change", args=[campaign.pk])
    form = client.get(page).context["adminform"].form
    data = {}
    for name, field in form.fields.items():
        value = field.prepare_value(form.initial.get(name))
        data[name] = "" if value is None else value
    assert client.post(page, {**data, **changes}).status_code == 302


def test_the_demo_can_be_loaded_again_and_keeps_changes(demo, run_command):
    counts = [model.objects.count() for model in (Site, Evidence, Draft, CampaignRun)]
    Campaign.objects.update(persona="CFO")
    run_command("load_demo")
    assert [m.objects.count() for m in (Site, Evidence, Draft, CampaignRun)] == counts
    assert Campaign.objects.get().persona == "CFO"
    assert {c.name[:5] for c in Company.objects.all()} == {"Demo "}
    assert not Evidence.objects.exclude(source_url__startswith="https://example.com/").exists()


def test_the_demo_never_mixes_with_research_or_the_working_crm(research, settings, run_command):
    with pytest.raises(CommandError, match="holds other records"):
        run_command("load_demo")
    settings.DATABASES["default"]["NAME"], before = (
        settings.VAR_DIR / "crm.sqlite3",
        settings.DATABASES["default"]["NAME"],
    )
    try:
        with pytest.raises(CommandError, match="separate database"):
            run_command("load_demo")
    finally:
        settings.DATABASES["default"]["NAME"] = before


def test_the_demo_refuses_a_database_with_requests(campaign, run_command):
    Lead.objects.create(
        submission_key="a" * 32,
        company="Testfirma",
        name="Test",
        email="a@example.com",
        headcount=5,
    )
    with pytest.raises(CommandError, match="Use an empty one"):
        run_command("load_demo")


@pytest.mark.parametrize(
    ("allowed", "working", "drafts"), [(True, False, 6), (False, False, 0), (True, True, 0)]
)
def test_only_the_demo_drafts_for_unverified_employers(
    demo, admin_client, settings, monkeypatch, allowed, working, drafts
):
    """Neither another database nor the setting alone is enough for the working CRM."""
    Campaign.objects.update(persona="CFO")
    settings.ALLOW_PREVIEWS = allowed
    monkeypatch.setattr("planning.refresh.is_working_database", lambda: working)
    page, run = refresh(admin_client, demo)
    assert run.settings["persona"] == "CFO"
    assert f"{drafts} drafts for {drafts // 6} employers" in page
    assert Draft.objects.filter(persona="CFO").count() == drafts
    if not drafts:
        assert "5 are not verified" in page


def test_a_verified_employer_without_a_contact_for_the_persona_gets_no_draft(demo, admin_client):
    site = Site.objects.get(site_id="demo-ahorn")  # Its only contact works in HR.
    staff = site.evidence.get(field="site_staff")
    site.evidence.filter(pk=staff.pk).update(confidence="verified")
    Site.objects.filter(pk=site.pk).update(site_staff=int(staff.value))
    _, run = refresh(admin_client, demo)
    assert run.results.get(site_ref="demo-ahorn").eligibility == "eligible"
    Campaign.objects.update(persona="CFO")
    page, run = refresh(admin_client, demo)
    assert run.results.get(site_ref="demo-ahorn").eligibility == "eligible"
    assert not Draft.objects.filter(persona="CFO").exists()
    assert "1 have no known contact for CFO" in page


def test_the_overview_says_when_its_results_are_older_than_the_campaign(demo, admin_client):
    def page():
        return admin_client.get("/admin/").content.decode()

    first = CampaignRun.objects.get()
    assert "changed after this run" not in page() and "order comes from" not in page()
    Campaign.objects.update(min_employees_at_site=200)
    assert "changed after this run" in page()
    later = run_campaign(Campaign.objects.get(), "research")  # A run without a research order.
    assert "changed after this run" not in page()
    assert f'Showing the saved run <a href="/admin/crm/campaignrun/{later.pk}' in page()
    assert "order comes from the earlier run" in page() and str(first.pk) in page()


def test_the_demo_starts_again_after_ordinary_edits(demo, run_command):
    copy = Campaign.objects.get()
    copy.pk, copy.version = None, "second"
    copy.save()
    company = Company.objects.create(company_id="own", name="Own test", data_class="research")
    Site.objects.create(
        site_id="own",
        company=company,
        city="Nürnberg",
        search_city="Nürnberg",
        data_class="research",
    )
    run_command("load_demo")
    assert CampaignRun.objects.count() == 1


def test_drafts_stay_on_the_page_of_their_first_run_and_are_counted_once(demo, admin_client):
    refresh(admin_client, demo)
    overview = admin_client.get("/admin/").content.decode()
    assert "<b>12</b> drafts on file for HR" in overview
    later, first = CampaignRun.objects.all()
    pages = [
        admin_client.get(reverse("admin:crm_campaignrun_change", args=[run.pk])).content.decode()
        for run in (first, later)
    ]
    assert "12 drafts first written in this run" in pages[0]
    assert "0 drafts first written in this run" in pages[1]


def test_the_draft_link_finds_the_same_city_under_another_name(demo, admin_client):
    Campaign.objects.update(city="Nuremberg", source_city="Nuremberg")
    page = admin_client.get("/admin/")
    query = page.context["overview"]["campaigns"][0]["drafts_query"]
    found = admin_client.get(f"{reverse('admin:outreach_draft_changelist')}?{query}")
    assert found.context["cl"].result_count == 12


@pytest.mark.parametrize(("words", "found"), [("demo-ahorn", 6), ("demo-ahor", 0), ("Ahorn", 6)])
def test_drafts_are_found_by_company_name_or_the_whole_place_id(demo, admin_client, words, found):
    """The link of a result searches its place ID, which may begin like another one."""
    page = admin_client.get(f"{reverse('admin:outreach_draft_changelist')}?q={words}")
    assert page.context["cl"].result_count == found


def test_a_ranking_uses_one_state_of_the_campaign(demo):
    """Another tab may save a new persona after this page was loaded."""
    Campaign.objects.update(persona="CFO")
    done = refresh_directly(demo, previews=True)  # The object still says HR.
    assert done.run.settings["persona"] == "CFO"
    ranks = ResearchRank.objects.filter(run=done.run, persona_contact=True)
    assert [rank.result.site_ref for rank in ranks] == ["demo-celesta"]


def test_a_persona_without_wording_is_ranked_but_not_drafted(demo, admin_client):
    Campaign.objects.update(persona="Head of Fun")
    page, run = refresh(admin_client, demo)
    assert "No approved copy for persona Head of Fun" in page
    assert (
        run.settings["persona"] == "Head of Fun"
        and not Draft.objects.filter(result__run=run).exists()
    )


def test_a_refresh_needs_a_post_and_the_right_to_change_campaigns(demo, admin_client, client):
    address = reverse("admin:campaign_refresh", args=[demo.pk])
    plan = reverse("admin:campaign_launch_plan", args=[demo.pk])
    assert admin_client.get(address).status_code == 405
    person = User.objects.create_user("reader", is_staff=True)
    rights = (
        "view_campaign",
        "view_scoreresult",
        "view_researchrank",
        "view_draft",
        "change_campaign",
    )
    client.force_login(person)
    assert client.get(plan).status_code == 403
    person.user_permissions.set(Permission.objects.filter(codename__in=rights))
    assert client.get(plan).status_code == 200
    runs = CampaignRun.objects.count()
    assert client.post(address).status_code == 403
    assert "Rank and draft for" not in client.get("/admin/").content.decode()
    assert CampaignRun.objects.count() == runs


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"city": "Bremen"}, ("Bremen", "Bremen", "Bremen", "Bremen")),
        ({"city": "Hamburg"}, ("Hamburg", "Mittelfranken", "Nürnberg", "Mittelfranken")),
        ({"city": "Bremen", "region": "Land"}, ("Bremen", "Land", "Nürnberg", "Mittelfranken")),
    ],
)
def test_a_new_city_brings_its_source_only_if_research_is_on_file(
    demo, admin_client, changes, expected
):
    save_campaign(admin_client, demo, **changes)
    demo.refresh_from_db()
    assert (demo.city, demo.region, demo.source_city, demo.source_region) == expected


def test_a_city_can_be_left_and_entered_again(demo, admin_client):
    """A newer empty discovery changes nothing, and a city without any uses its last run."""
    found = demo.discoveries.get(city="Bremen")
    found.pk, found.coverage_warning = None, "No companies here."
    found.save()
    save_campaign(admin_client, demo, city="Bremen")
    demo.refresh_from_db()
    assert (demo.region, demo.source_city) == ("Bremen", "Bremen")
    demo.discoveries.filter(city="Nürnberg").delete()
    save_campaign(admin_client, demo, city="Nürnberg")
    demo.refresh_from_db()
    assert (demo.region, demo.source_city, demo.source_region) == (
        "Mittelfranken",
        "Nürnberg",
        "Mittelfranken",
    )


def test_a_call_is_created_only_by_a_person_with_the_right(demo, admin_client, client):
    address = reverse("admin:outreach_voicecall_simulate", args=[demo.pk])
    assert admin_client.get(address).status_code == 405
    client.force_login(User.objects.create_user("clerk", is_staff=True))
    assert client.post(address).status_code == 403
    assert not VoiceCall.objects.exists()
    answer = admin_client.post(address)
    call = VoiceCall.objects.get()
    assert answer.url == reverse("admin:outreach_voicecall_talk", args=[call.pk])
    assert call.site.data_class == "synthetic"


def test_the_call_page_can_say_what_is_missing(demo, admin_client, settings, tmp_path, monkeypatch):
    admin_client.post(reverse("admin:outreach_voicecall_simulate", args=[demo.pk]))
    address = reverse("admin:outreach_voicecall_status", args=[VoiceCall.objects.get().pk])
    tool = tmp_path / "tool"
    tool.touch()
    names = ("python", "listen_model", "speak_model")
    settings.VOICE = {**settings.VOICE, **dict.fromkeys(names, tool)}
    monkeypatch.setattr("outreach.voice_views.has_model", lambda ai: True)
    assert admin_client.get(address).json() == {"missing": []}
    settings.VOICE = {**settings.VOICE, "speak_model": tmp_path / "gone.onnx"}
    monkeypatch.setattr("outreach.voice_views.has_model", lambda ai: False)
    missing = admin_client.get(address).json()["missing"]
    assert "gone.onnx" in missing[0] and demo.as_settings()["ai"]["model"] in missing[1]


def test_an_ad_file_is_shown_only_while_it_is_what_was_registered(
    demo, admin_client, client, settings
):
    version = CreativeVersion.objects.get(creative_id="DEMO-HR-1")

    def get(name, who=admin_client):
        return who.get(reverse("admin:creative_creativeversion_file", args=[version.pk, name]))

    assert b"".join(get("static.png").streaming_content).startswith(b"\x89PNG")
    client.force_login(User.objects.create_user("clerk", is_staff=True))
    assert get("static.png", client).status_code == 403
    assert get("brief.json").status_code == 404 and get("..").status_code == 404
    folder = settings.VAR_DIR / "creatives" / "demo-ads" / "approved" / "DEMO-HR-1"
    (folder / "static.png").write_bytes(b"changed")
    assert get("static.png").status_code == 404


def test_a_recommendation_belongs_to_the_ad_on_the_page(demo, admin_client):
    for version in CreativeVersion.objects.all():
        page = admin_client.get(
            reverse("admin:creative_creativeversion_change", args=[version.pk])
        ).content.decode()
        own = PerformanceResult.objects.get(version=version)
        assert f"{version.creative_id} ({version.variant_id})" in page
        assert f"{own.impressions} impressions, {own.clicks} clicks" in page
        rest = PerformanceResult.objects.exclude(version=version)
        clicks, shown = sum(r.clicks for r in rest), sum(r.impressions for r in rest)
        change = round(100 * (own.clicks / own.impressions * shown / clicks - 1))
        side = "above" if change > 0 else "below"
        assert f"The click through rate is {abs(change)}% {side} the comparison" in page
        assert ("<strong>Promising</strong>" in page) == (version.creative_id == "DEMO-HR-1")
        others = CreativeVersion.objects.exclude(pk=version.pk)
        assert not any(other.variant_id in page for other in others)


@pytest.mark.parametrize(
    ("right", "shown", "permission"),
    [
        ("view_scoreresult", "group: ready", "view_researchrank"),
        ("view_scoreresult", "on the company page", "view_contact"),
        ("view_creativeversion", "impressions", "view_performanceresult"),
    ],
)
def test_related_tables_need_their_own_right(demo, client, right, shown, permission):
    person = User.objects.create_user("clerk", is_staff=True)
    person.user_permissions.set(Permission.objects.filter(codename=right))
    client.force_login(person)
    result = CampaignRun.objects.latest("created_at").results.get(site_ref="demo-ahorn")
    page = reverse("admin:crm_scoreresult_change", args=[result.pk])
    if right == "view_creativeversion":
        version = CreativeVersion.objects.get(creative_id="DEMO-HR-1")
        page = reverse("admin:creative_creativeversion_change", args=[version.pk])
    assert shown not in client.get(page).content.decode()
    person.user_permissions.add(Permission.objects.get(codename=permission))
    assert shown in client.get(page).content.decode()


def test_the_demo_file_names_no_real_address():
    text = (load_demo.settings.CAMPAIGNS_DIR / "demo.json").read_text(encoding="utf-8")
    names = [e["name"] for c in json.loads(text)["cities"] for e in c["employers"]]
    assert names and all(name.startswith("Demo ") for name in names) and "http" not in text
