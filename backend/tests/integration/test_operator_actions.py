"""What an operator can do on the start page and the pages behind it. All records are invented."""

import json
import shutil
import uuid

import pytest
from django.contrib.auth.models import Permission, User
from django.core.management import CommandError
from django.urls import reverse
from django.utils import timezone

from creative.models import CreativeVersion, PerformanceResult
from crm.management.commands._shared import find_run
from crm.models import Campaign, CampaignRun, Company, Contact, Evidence, Site
from discovery.models import Candidate, ResearchRank
from engines.lead_engine.verification import run_campaign
from inbound.models import Lead
from outreach.models import Draft, VoiceCall
from planning.refresh import refresh as refresh_directly
from tests.examples import EMPLOYERS
from tests.examples import load as load_examples
from tests.integration.test_voice_page import speech_tools  # noqa: F401


@pytest.fixture
def filled(db, settings, tmp_path, tmp_path_factory, run_command, speech_tools):  # noqa: F811
    """A database after the first start, with ads, and with the invented employers of the tests."""
    settings.VAR_DIR, drawn = tmp_path, tmp_path_factory.getbasetemp() / "drawn-ads"
    if drawn.exists():  # Drawing them for every test would take long.
        shutil.copytree(drawn, tmp_path / "creatives")
    # Four ads instead of 60, which take two minutes to draw.
    settings.LAUNCH_ADS = {str(settings.TEST_DATA_DIR / "ads.json"): "launch-1"}
    run_command("fill_empty_database")
    load_examples()
    if not drawn.exists():
        shutil.copytree(tmp_path / "creatives", drawn)
    return Campaign.objects.get()


@pytest.fixture
def make_real_office(filled):
    def make():
        company = Company.objects.create(company_id="real", name="Real GmbH", data_class="research")
        values = {"site_id": "real", "city": filled.city, "search_city": filled.city}
        return Site.objects.create(company=company, data_class="research", **values)

    return make


def refresh(client, campaign):
    page = client.post(reverse("admin:campaign_refresh", args=[campaign.pk]), follow=True)
    return page.content.decode(), CampaignRun.objects.latest("created_at")


def test_a_double_click_makes_one_run_and_a_later_click_another(admin_client, filled):
    address = reverse("admin:campaign_refresh", args=[filled.pk])
    before = CampaignRun.objects.count()
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    admin_client.post(address, {"request": first})
    drafts = Draft.objects.count()
    again = admin_client.post(address, {"request": first}, follow=True)
    assert "already" in again.content.decode()
    assert (CampaignRun.objects.count(), Draft.objects.count()) == (before + 1, drafts)
    admin_client.post(address, {"request": second})
    assert CampaignRun.objects.count() == before + 2


def test_a_request_of_another_campaign_or_without_sense_makes_no_run(admin_client, filled):
    address = reverse("admin:campaign_refresh", args=[filled.pk])
    values = {f.name: getattr(filled, f.name) for f in Campaign._meta.fields if f.name != "id"}
    other = Campaign.objects.create(**{**values, "city": "Bremen", "version": "x"})
    request = str(uuid.uuid4())
    admin_client.post(address, {"request": request})
    before = CampaignRun.objects.count()
    elsewhere = reverse("admin:campaign_refresh", args=[other.pk])
    assert admin_client.post(elsewhere, {"request": request}).status_code == 400
    assert admin_client.post(address, {"request": "x"}).status_code == 400
    assert CampaignRun.objects.count() == before


def save_campaign(client, campaign, **changes):
    page = reverse("admin:crm_campaign_change", args=[campaign.pk])
    form = client.get(page).context["adminform"].form
    data = {}
    for name, field in form.fields.items():
        value = field.prepare_value(form.initial.get(name))
        data[name] = "" if value is None else value
    assert client.post(page, {**data, **changes}).status_code == 302


def test_a_new_database_can_be_loaded_again_and_keeps_changes(filled, run_command):
    counts = [model.objects.count() for model in (Site, Evidence, Draft, CampaignRun)]
    Campaign.objects.update(persona="CFO")
    run_command("fill_empty_database")
    assert [m.objects.count() for m in (Site, Evidence, Draft, CampaignRun)] == counts
    assert Campaign.objects.get().persona == "CFO"
    assert {c.name[:5] for c in Company.objects.all()} == {"Examp"}
    assert not Evidence.objects.exclude(source_url__startswith="https://example.com/").exists()


def test_a_new_database_holds_no_company_and_says_so(db, run_command, admin_client):
    run_command("fill_empty_database")
    for model in (Company, Site, Candidate, Contact, CampaignRun, Draft, Lead):
        assert not model.objects.exists(), model
    (shown,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    assert (shown["state"], shown["research"]) == ("no_saved_run", False)
    assert admin_client.get("/api/v1/leads/").json()["total"] == 0
    assert admin_client.get("/api/v1/outreach/").json()["total"] == 0


def test_real_research_sets_the_invented_employers_aside(filled, admin_client, make_real_office):
    """In the same database. What was done with them stays, but nothing new is made from them."""
    draft = Draft.objects.first()
    assert draft
    person = User.objects.get(username="admin")
    review = {"status": "approved", "reviewed_by": person, "reviewed_at": timezone.now()}
    Draft.objects.filter(pk=draft.pk).update(**review)
    examples, before = CampaignRun.objects.get(), Draft.objects.count()
    assert admin_client.get("/api/v1/outreach/").json()["total"] == 3
    make_real_office()
    with pytest.raises(CommandError, match="No research run found"):
        find_run(None)  # What the draft commands ask. Not the run with the examples.
    (shown,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    assert (shown["state"], shown["research"], shown["run_id"]) == ("no_saved_run", True, None)
    assert admin_client.get("/api/v1/outreach/").json()["total"] == 0
    _, run = refresh(admin_client, filled)
    assert [result.company_name for result in run.results.all()] == ["Real GmbH"]
    (shown,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    assert (shown["companies"], shown["synthetic"]) == (1, False)
    # The old run is still there with its results, drafts and the review, and is marked.
    assert examples.results.count() == 5 and Draft.objects.count() == before
    assert Draft.objects.get(pk=draft.pk).status == "approved"
    runs = {row["id"]: row for row in admin_client.get("/api/v1/leads/").json()["runs"]}
    assert (runs[str(examples.pk)]["synthetic"], runs[str(run.pk)]["synthetic"]) == (True, False)
    old = admin_client.get(f"/api/v1/outreach/?run={examples.pk}").json()
    assert old["total"] == 3 and all(item["synthetic"] for item in old["sequences"])
    # No other list, page or command goes back to them.
    settings_page = admin_client.get(f"/api/v1/campaigns/{filled.pk}/").json()
    assert "Bremen" not in str(settings_page["choices"]["cities"])
    admin_list = reverse("admin:outreach_draft_changelist")
    assert "Example " not in admin_client.get(admin_list).content.decode()
    of_the_run = admin_client.get(f"{admin_list}?result__run__id__exact={examples.pk}")
    assert "Example " in of_the_run.content.decode()


def test_every_persona_gets_drafts_for_employers_worth_researching(filled, admin_client):
    """Also where nobody with this role is known: then the draft is written to the role."""
    Campaign.objects.update(persona="CFO")
    page, run = refresh(admin_client, filled)
    assert run.settings["persona"] == "CFO"
    assert "Employers with drafts: 3. Messages: 18, of which 18 are new." in page
    assert "No CFO is known yet at 2 of these employers. Find the person first." in page
    assert "Without drafts because facts are missing: " in page
    drafts = Draft.objects.filter(persona="CFO")
    assert drafts.count() == 18 and all(draft.is_internal_preview for draft in drafts)
    named = {draft.result.site_ref for draft in drafts if "Celesta" in draft.result.company_name}
    assert named == {"example-celesta"}


def test_a_verified_employer_without_a_contact_is_written_to_the_role(filled, admin_client):
    site = Site.objects.get(site_id="example-ahorn")  # Its only contact works in HR.
    staff = site.evidence.get(field="site_staff")
    site.evidence.filter(pk=staff.pk).update(confidence="verified")
    Site.objects.filter(pk=site.pk).update(site_staff=int(staff.value))
    Campaign.objects.update(persona="CFO")
    _, run = refresh(admin_client, filled)
    assert run.results.get(site_ref="example-ahorn").eligibility == "eligible"
    drafts = Draft.objects.filter(persona="CFO", result__site_ref="example-ahorn")
    assert drafts.count() == 6 and not drafts.exclude(status="pending").exists()


def test_the_overview_says_when_its_results_are_older_than_the_campaign(filled, admin_client):
    def page():
        return admin_client.get("/admin/").content.decode()

    assert "changed after this run" not in page() and "order comes from" not in page()
    Campaign.objects.update(min_employees_at_site=200)
    assert "changed after this run" in page()
    later = run_campaign(Campaign.objects.get(), "research")  # A run without a research order.
    assert "changed after this run" not in page()
    assert f'Showing the saved run <a href="/admin/crm/campaignrun/{later.pk}' in page()
    assert "order comes from an earlier run" in page()


def test_a_new_database_starts_again_after_ordinary_edits(filled, run_command):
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
    run_command("fill_empty_database")
    assert CampaignRun.objects.count() == 1


def test_drafts_stay_on_the_page_of_their_first_run_and_are_counted_once(filled, admin_client):
    refresh(admin_client, filled)
    overview = admin_client.get("/admin/").content.decode()
    assert "<b>18</b> drafts on file for HR" in overview
    later, first = CampaignRun.objects.all()
    pages = [
        admin_client.get(reverse("admin:crm_campaignrun_change", args=[run.pk])).content.decode()
        for run in (first, later)
    ]
    assert "18 drafts first written in this run" in pages[0]
    assert "0 drafts first written in this run" in pages[1]


def test_the_draft_link_finds_the_same_city_under_another_name(filled, admin_client):
    Campaign.objects.update(city="Nuremberg", source_city="Nuremberg")
    page = admin_client.get("/admin/")
    query = page.context["overview"]["campaigns"][0]["drafts_query"]
    found = admin_client.get(f"{reverse('admin:outreach_draft_changelist')}?{query}")
    assert found.context["cl"].result_count == 18


@pytest.mark.parametrize(
    ("words", "found"), [("example-ahorn", 6), ("example-ahor", 0), ("Ahorn", 6)]
)
def test_drafts_are_found_by_company_name_or_the_whole_place_id(filled, admin_client, words, found):
    """The link of a result searches its place ID, which may begin like another one."""
    page = admin_client.get(f"{reverse('admin:outreach_draft_changelist')}?q={words}")
    assert page.context["cl"].result_count == found


def test_a_ranking_uses_one_state_of_the_campaign(filled):
    """Another tab may save a new persona after this page was loaded."""
    Campaign.objects.update(persona="CFO")
    done = refresh_directly(filled)  # The object still says HR.
    assert done.run.settings["persona"] == "CFO"
    ranks = ResearchRank.objects.filter(run=done.run, persona_contact=True)
    assert [rank.result.site_ref for rank in ranks] == ["example-celesta"]


def test_a_persona_without_wording_is_ranked_but_not_drafted(filled, admin_client):
    Campaign.objects.update(persona="Head of Fun")
    page, run = refresh(admin_client, filled)
    assert "No approved copy for persona Head of Fun" in page
    assert (
        run.settings["persona"] == "Head of Fun"
        and not Draft.objects.filter(result__run=run).exists()
    )


def test_a_refresh_needs_a_post_and_the_right_to_change_campaigns(filled, admin_client, client):
    address = reverse("admin:campaign_refresh", args=[filled.pk])
    plan = reverse("admin:campaign_launch_plan", args=[filled.pk])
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
    filled, admin_client, changes, expected
):
    save_campaign(admin_client, filled, **changes)
    filled.refresh_from_db()
    assert (filled.city, filled.region, filled.source_city, filled.source_region) == expected


def test_a_city_can_be_left_and_entered_again(filled, admin_client):
    """A newer empty discovery changes nothing, and a city without any uses its last run."""
    found = filled.discoveries.get(city="Bremen")
    found.pk, found.coverage_warning = None, "No companies here."
    found.save()
    save_campaign(admin_client, filled, city="Bremen")
    filled.refresh_from_db()
    assert (filled.region, filled.source_city) == ("Bremen", "Bremen")
    filled.discoveries.filter(city="Nürnberg").delete()
    save_campaign(admin_client, filled, city="Nürnberg")
    filled.refresh_from_db()
    assert (filled.region, filled.source_city, filled.source_region) == (
        "Mittelfranken",
        "Nürnberg",
        "Mittelfranken",
    )


def test_a_call_is_created_only_by_a_person_with_the_right(filled, admin_client, client):
    address = reverse("admin:outreach_voicecall_simulate", args=[filled.pk])
    assert admin_client.get(address).status_code == 405
    client.force_login(User.objects.create_user("clerk", is_staff=True))
    assert client.post(address).status_code == 403
    assert not VoiceCall.objects.exists()
    answer = admin_client.post(address)
    call = VoiceCall.objects.get()
    assert answer.url == reverse("admin:outreach_voicecall_talk", args=[call.pk])
    assert call.site.data_class == "synthetic"


def test_the_call_page_can_say_what_is_missing(
    filled, admin_client, settings, tmp_path, monkeypatch
):
    admin_client.post(reverse("admin:outreach_voicecall_simulate", args=[filled.pk]))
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
    assert "gone.onnx" in missing[0] and filled.as_settings()["ai"]["model"] in missing[1]


def test_an_ad_file_is_shown_only_while_it_is_what_was_registered(
    filled, admin_client, client, settings
):
    version = CreativeVersion.objects.get(creative_id="TEST-HR-1")

    def get(name, who=admin_client):
        return who.get(reverse("admin:creative_creativeversion_file", args=[version.pk, name]))

    assert b"".join(get("static.png").streaming_content).startswith(b"\x89PNG")
    client.force_login(User.objects.create_user("clerk", is_staff=True))
    assert get("static.png", client).status_code == 403
    assert get("brief.json").status_code == 404 and get("..").status_code == 404
    folder = settings.VAR_DIR / "creatives" / "launch-1" / "approved" / "TEST-HR-1"
    (folder / "static.png").write_bytes(b"changed")
    assert get("static.png").status_code == 404


def test_a_recommendation_belongs_to_the_ad_on_the_page(filled, admin_client):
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
        assert ("<strong>Promising</strong>" in page) == (version.creative_id == "TEST-HR-1")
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
def test_related_tables_need_their_own_right(filled, client, right, shown, permission):
    person = User.objects.create_user("clerk", is_staff=True)
    person.user_permissions.set(Permission.objects.filter(codename=right))
    client.force_login(person)
    result = CampaignRun.objects.latest("created_at").results.get(site_ref="example-ahorn")
    page = reverse("admin:crm_scoreresult_change", args=[result.pk])
    if right == "view_creativeversion":
        version = CreativeVersion.objects.get(creative_id="TEST-HR-1")
        page = reverse("admin:creative_creativeversion_change", args=[version.pk])
    assert shown not in client.get(page).content.decode()
    person.user_permissions.add(Permission.objects.get(codename=permission))
    assert shown in client.get(page).content.decode()


def test_the_examples_name_no_real_address():
    text = EMPLOYERS.read_text(encoding="utf-8")
    names = [e["name"] for c in json.loads(text)["cities"] for e in c["employers"]]
    assert names and all(name.startswith("Example ") for name in names) and "http" not in text


def test_every_employer_that_is_ready_gets_drafts_and_not_only_ten(filled, admin_client):
    ready = Site.objects.get(site_id="example-ahorn")
    facts = list(ready.evidence.all())
    for number in range(12):
        company = Company.objects.create(
            company_id=f"example-more-{number}",
            name=f"Example More{number} GmbH",
            data_class="research",
        )
        site = Site.objects.get(pk=ready.pk)
        site.pk, site.site_id, site.company = None, company.company_id, company
        site.address = f"Testweg {100 + number}"
        site.save()
        place = Candidate.objects.get(candidate_id="example-ahorn")
        place.pk, place.candidate_id, place.name = None, company.company_id, company.name
        place.address = site.address
        place.save()
        person = Contact.objects.get(company=ready.company)
        person.pk, person.company = None, company
        person.source_url = f"https://example.com/more-{number}/contact"
        person.save()
        for fact in facts:
            values = {f.name: getattr(fact, f.name) for f in fact._meta.fields if f.name != "id"}
            values["source_url"] = f"https://example.com/more-{number}/{fact.field}"
            if fact.field in ("listed_address", "address"):
                values["value"] = site.address
            Evidence.objects.create(**{**values, "site": site})
    page, run = refresh(admin_client, filled)
    assert "Employers with drafts: 15." in page and "has no matching source" not in page
    assert Draft.objects.filter(result__run=run).values("result").distinct().count() >= 12


def test_ads_kept_from_a_campaign_with_another_price_are_drawn_again(
    campaign, run_command, settings, tmp_path
):
    settings.VAR_DIR = tmp_path
    ads = str(settings.TEST_DATA_DIR / "ads.json")
    settings.LAUNCH_ADS = {ads: "kept"}
    run_command("make_creatives", ads, output="kept", campaign=campaign.version)
    Campaign.objects.update(offer_min_cents=800)
    text = run_command("fill_empty_database")
    assert "Drawing the ads" in text
    assert CreativeVersion.objects.count() == 4
