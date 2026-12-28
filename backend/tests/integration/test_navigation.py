"""The same navigation on every staff page, and what the list of saved runs says."""

import re

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse

from crm.models import CampaignRun
from discovery.models import ResearchRank
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine import voice
from outreach.models import Draft

SECTIONS = ["Overview", "Leads", "Outreach", "Voice", "Creatives", "Inbound"]
RUNS = "admin:crm_campaignrun_changelist"


def navigation(client, address):
    """Names in order, and the marked one."""
    page = client.get(address).content.decode()
    nav = re.search(r'<nav class="worknav".*?</nav>', page, re.S)
    if not nav:
        return [], None
    names = re.findall(r"<a [^>]*>([^<]+)</a>", nav[0])
    return names, next(iter(re.findall(r'aria-current="\w+">([^<]+)<', nav[0])), None)


@pytest.mark.parametrize(
    ("page", "section"),
    [
        ("index", "Overview"),
        ("crm_campaign_changelist", "Overview"),
        ("crm_campaignrun_changelist", "Leads"),
        ("crm_scoreresult_changelist", "Leads"),
        ("crm_company_changelist", "Leads"),
        ("outreach_draft_changelist", "Outreach"),
        ("outreach_voicecall_changelist", "Voice"),
        ("creative_creativeversion_changelist", "Creatives"),
        ("creative_performanceresult_changelist", "Creatives"),
        ("inbound_lead_changelist", "Inbound"),
        ("inbound_followuptask_changelist", "Inbound"),
    ],
)
def test_every_list_has_the_same_navigation(admin_client, page, section):
    assert navigation(admin_client, reverse(f"admin:{page}")) == (SECTIONS, section)


def test_pages_with_their_own_layout_have_it_too(admin_client, campaign):
    call = voice.create_call(campaign, "Musterwerk", "en")
    talk = reverse("admin:outreach_voicecall_talk", args=[call.pk])
    assert navigation(admin_client, talk) == (SECTIONS, "Voice")
    plan = reverse("admin:campaign_launch_plan", args=[campaign.pk])
    assert navigation(admin_client, plan) == (SECTIONS, "Overview")


def test_the_navigation_only_offers_what_a_person_may_open(client, db, django_user_model):
    assert navigation(client, reverse("admin:login")) == ([], None)
    user = django_user_model.objects.create_user("runner", is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename="view_campaignrun"))
    client.force_login(user)
    assert navigation(client, reverse(RUNS)) == (["Overview", "Leads"], "Leads")


def test_the_public_page_shows_no_staff_navigation(settings):
    text = (settings.BASE_DIR / "inbound/templates/inbound/base.html").read_text()
    assert "worknav" not in text


def cells(page, number=0):
    row = re.findall(r"<tr>.*?</tr>", page.partition("<tbody>")[2], re.S)[number]
    found = re.findall(r'<t[dh] class="field-(\w+)[^"]*">(.*?)</t[dh]>', row, re.S)
    return {name: re.sub(r"<[^>]+>", "", value) for name, value in found}


def test_a_saved_run_says_what_it_is_and_what_it_produced(admin_client, research):
    run = run_campaign(research, "research")
    page = admin_client.get(reverse(RUNS)).content.decode()
    row = cells(page)
    assert row["campaign_name"] == f"{research.city}, {research.persona}"
    companies = run.results.values("site__company").distinct().count()
    assert companies > 1
    assert row["employers"] == str(companies)
    assert (row["ready"], row["qualified"]) == ("Not ranked", "0")
    assert (row["drafted"], row["approved"]) == ("0", "0")
    assert re.fullmatch(r"\d{1,2} \w{3} \d{4}, \d\d:\d\d", row["saved"])
    assert row["records"] == "Public research"
    assert row["open_run"].startswith("Open run")
    assert reverse("admin:crm_campaignrun_change", args=[run.pk]) in page
    assert str(run.pk) not in re.sub(r'(?:href|value)="[^"]*"', "", page)  # Not to be read.
    for word in ("Research-ready", "Qualified", "Drafted", "Approved"):
        assert f"<dt>{word}</dt>" in page


def test_the_numbers_of_a_run_are_counted_once(admin_client, research, django_user_model):
    """Several drafts, results and ranks of one run must not multiply each other."""
    from discovery.models import ResearchRank

    run = run_campaign(research, "research")
    first, second = run.results.all()[:2]
    for rank, result in enumerate((first, second), 1):
        ResearchRank.objects.create(
            run=run,
            result=result,
            rank=rank,
            group="ready",
            points=50,
            tied=1,
            contact_kind="none",
            persona_contact=False,
            as_of="2026-12-28",
        )
    for step in (1, 2, 3):
        Draft.objects.create(
            input_key=f"key-{step}",
            result=first,
            persona=research.persona,
            channel="linkedin",
            step=step,
            template_version="t",
            provenance=[{"field": "x"}],
            body="Text",
        )
    reviewer = django_user_model.objects.create_user("reviewer", is_staff=True)
    Draft.objects.get(step=1).review(reviewer, approve=True)
    row = cells(admin_client.get(reverse(RUNS)).content.decode())
    assert (row["ready"], row["drafted"], row["approved"]) == ("2", "3", "1")


def test_draft_numbers_need_the_right_to_see_drafts(client, research, django_user_model):
    run_campaign(research, "research")
    user = django_user_model.objects.create_user("runner", is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename="view_campaignrun"))
    client.force_login(user)
    row = cells(client.get(reverse(RUNS)).content.decode())
    assert row["campaign_name"] and "open_run" in row
    assert not {"employers", "ready", "qualified", "drafted", "approved", "records"} & set(row)


def test_the_run_page_links_only_what_a_person_may_open(client, research, django_user_model):
    run = run_campaign(research, "research")
    address = reverse("admin:crm_campaignrun_change", args=[run.pk])
    for right, links in (
        ("view_scoreresult", ["crm/scoreresult"]),
        ("view_draft", ["outreach/draft"]),
        ("view_company", []),
    ):
        user = django_user_model.objects.create_user(right, is_staff=True)
        codes = ("view_campaignrun", right)
        user.user_permissions.set(Permission.objects.filter(codename__in=codes))
        client.force_login(user)
        page = client.get(address).content.decode()
        assert re.findall(r'class="runlink" href="/admin/([^?]+)/\?', page) == links


def test_a_run_without_a_ranking_does_not_say_zero_are_ready(admin_client, research):
    run = run_campaign(research, "research")
    assert not ResearchRank.objects.filter(run=run).exists()
    row = cells(admin_client.get(reverse(RUNS)).content.decode())
    assert row["ready"] == "Not ranked"


def test_an_empty_list_and_an_empty_city_say_what_to_do(admin_client, research):
    page = admin_client.get(reverse(RUNS)).content.decode()
    assert "No run is saved yet" in page and reverse("admin:index") in page
    research.city = "Hamburg"
    research.save()
    run_campaign(research, "research")
    row = cells(admin_client.get(reverse(RUNS)).content.decode())
    assert (row["employers"], row["records"]) == ("None on file", "No data for this city")


def test_a_run_page_keeps_technical_values_in_the_details(admin_client, research):
    run = run_campaign(research, "research")
    page = admin_client.get(reverse("admin:crm_campaignrun_change", args=[run.pk])).content.decode()
    plain, _, details = page.partition("Technical details")
    assert "field-city" in plain and "field-sites" in plain
    assert "field-settings" in details and "field-settings" not in plain
    assert CampaignRun.objects.count() == 1


def test_the_two_scores_are_told_apart(admin_client, research):
    run = run_campaign(research, "research")
    page = admin_client.get(reverse("admin:crm_scoreresult_changelist")).content.decode()
    assert "Verified score" in page and "research points" in page
    one = reverse("admin:crm_scoreresult_change", args=[run.results.latest("pk").pk])
    assert "from confirmed facts only" in admin_client.get(one).content.decode()
