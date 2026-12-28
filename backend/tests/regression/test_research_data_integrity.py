"""Findings of the independent reviews of 28 December 2026: cities, people, data and money."""

import datetime as dt
import importlib
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission, User
from django.urls import reverse
from django.utils import timezone

from crm import contacts
from crm.importers import import_sites
from crm.models import Company, Contact, Evidence, Site
from discovery.models import Candidate, DiscoveryRun
from engines.creative_engine import copywriter
from engines.lead_engine import decision_makers, discovery, enrichment, headcount
from engines.lead_engine.targets import import_targets
from inbound.models import FollowUpTask, Lead
from integrations.scraping.web import Fetcher, Forbidden, Reply
from planning import overview, report
from planning.economics import Model
from tests.integration.test_audit import FakeWeb
from tests.integration.test_creatives import BRIEFS
from tests.integration.test_discovery import extract, office  # noqa: F401
from tests.integration.test_imports import rewrite_csv

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 12, 28)
HOME = "https://alpha.example/"


# --- websites that do not want automated reading ---------------------------------------------


class Banning(FakeWeb):
    """Some addresses are forbidden, perhaps only after a redirect to another website."""

    def __init__(self, pages, banned):
        super().__init__(pages)
        self.banned = banned

    def get(self, url):
        if url in self.banned:
            raise Forbidden("Text and data mining is reserved", self.banned[url])
        return super().get(url)


def test_a_ban_behind_a_redirect_names_both_websites():
    web = Banning({}, {HOME: "https://alpha-group.example/"})
    visit = enrichment._visit("alpha.example", web)
    assert set(visit.banned) == {HOME, "https://alpha-group.example/"}
    assert set(web.forgotten) == {HOME, "https://alpha-group.example/"}


def test_the_reader_says_which_address_refused(campaign, tmp_path):
    def send(url, *rest, **more):
        if url.endswith("robots.txt"):
            return Reply(404, {}, b"")
        if "group" in url:
            headers = {"tdm-reservation": "1", "content-type": "text/html"}
            return Reply(200, headers, b"x")
        return Reply(302, {"location": "https://alpha-group.example/"}, b"")

    web = Fetcher(
        campaign.later_settings["source_limits"], tmp_path, send=send,
        sleep=lambda s: None, resolve=lambda host: ["93.184.216.34"],
    )  # fmt: skip
    with pytest.raises(Forbidden) as refusal:
        web.get(HOME)
    assert refusal.value.url == "https://alpha-group.example/"


@pytest.mark.parametrize("extra_pages", [0, 3])
def test_a_ban_on_one_page_removes_what_came_from_it(campaign, extract, extra_pages):  # noqa: F811
    """The rest of the website allows reading, so only this page's findings go."""
    deep = HOME + "karriere/standort-nuernberg"
    page = deep if extra_pages else HOME + "karriere"
    staff = "<p>An unserem Standort in Nürnberg arbeiten 120 Beschäftigte.</p>"
    pages = {
        HOME: '<a href="/karriere">Karriere</a><a href="/standort">Standort</a>',
        HOME + "standort": staff,
        HOME + "karriere": '<a href="/karriere/standort-nuernberg">Jobs in Nürnberg</a>',
    }
    pages[page] = pages.get(page, "") + staff
    path = extract((10, 0.01, office("Alpha GmbH", website="alpha.example")))
    run = discovery.discover(campaign, path)
    discovery.choose_sample(run, size=1, seed=1)
    discovery.promote_sample(run)

    def sources(banned):
        enrichment.audit_sample(run, Banning(pages, banned), extra_pages=extra_pages)
        found = Evidence.objects.filter(field="site_staff")
        return set(found.values_list("source_url", flat=True))

    assert sources({}) == {page, HOME + "standort"}
    assert sources({page: page}) == {HOME + "standort"}


# --- people ----------------------------------------------------------------------------------


@pytest.fixture
def company():
    return Company.objects.create(data_class="research", company_id="alpha", name="Alpha GmbH")


@pytest.mark.parametrize(
    "title", ["Dipl.-Kfm.", "M.Sc.", "B.Sc.", "LL.M.", "Ph.D.", "Mag.", "Dipl.-Ing. (FH)", "Dr."]
)
def test_an_academic_title_does_not_make_another_person(company, title):
    contact = contacts.add_contact(company, "Erika Beispiel", "HR", HOME, TODAY)
    contact.delete()
    for spelling in (f"{title} Erika Beispiel", f"Erika Beispiel, {title}"):
        assert contacts.add_contact(company, spelling, "HR", HOME, TODAY) is None, spelling


def test_a_first_name_that_looks_like_a_title_stays():
    assert contacts.person_key("Phil Beispiel") != contacts.person_key("Erika Beispiel")
    assert contacts.person_key("Ma Beispiel") != contacts.person_key("Beispiel")


def test_an_erasure_from_earlier_today_still_counts(company):
    from crm.models import ErasedContact

    earlier = contacts._fingerprint(company, "beispiel erika kfm")
    ErasedContact.objects.create(key=earlier)
    assert contacts.is_erased(company, "Dipl.-Kfm. Erika Beispiel")


def test_an_import_keeps_the_name_out_of_the_evidence_address(campaign, tmp_path):
    def name_in_address(rows):
        rows[0]["public_executive"] = "Erika Beispiel"
        rows[0]["executive_and_address_source"] = HOME + "team/erika-beispiel"

    import_sites(Path(rewrite_csv(tmp_path, name_in_address)), search_city="Nürnberg")
    assert not Evidence.objects.filter(source_url__contains="erika").exists()
    assert Evidence.objects.filter(source_url=HOME, field="public_executive").exists()
    assert Contact.objects.get(name="Erika Beispiel").source_url.endswith("erika-beispiel")


@pytest.mark.parametrize(
    "text",
    [
        "Offene Stellen\nEinkäufer",
        "Aktuelle Angebote\nEinkäufer",
        "Max Muster, Einkaufsleiter der Beispiel AG",
        "Max Muster, Einkaufsleiter bei Beispiel",
        "Max Muster, Einkaufsleiter-Assistent",
        "Max Muster\nLeiter Personal Assistenz",
    ],
)
def test_who_is_not_this_companys_contact(text):
    assert decision_makers.staff_contacts(text) == []


def test_a_department_behind_the_title_is_still_a_contact():
    for role in ("Einkaufsleiter", "Leiterin Personal", "Einkaufsleiter der Gruppe"):
        assert decision_makers.staff_contacts(f"Max Muster, {role}"), role


# --- places ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("city", "sentence"),
    [
        ("Essen", "In unserem Büro erhalten 120 Mitarbeitende ein kostenloses Mittagessen."),
        ("Essen", "Im Büro können 120 Mitarbeitende kostenlos essen."),
        ("Hof", "Im Büro am Bahnhof arbeiten 120 Mitarbeitende."),
        ("Halle", "Im Büro neben der Lagerhalle arbeiten 120 Mitarbeitende."),
        ("Frankfurt am Main", "Am Standort Frankfurt (Oder) arbeiten 80 Beschäftigte."),
        ("Frankfurt am Main", "Am Standort Frankfurt an der Oder arbeiten 80 Beschäftigte."),
    ],
)
def test_another_word_or_town_is_not_this_city(city, sentence):
    assert not [c for c in headcount.staff_claims(sentence, city) if c.scope in ("site", "city")]


@pytest.mark.parametrize(
    ("city", "sentence"),
    [
        ("Essen", "Am Standort Essen arbeiten 120 Mitarbeitende."),
        ("Frankfurt am Main", "Am Standort Frankfurt arbeiten 80 Beschäftigte."),
        ("Frankfurt (Oder)", "Am Standort Frankfurt (Oder) arbeiten 80 Beschäftigte."),
        ("Nürnberg", "In unserem Nürnberger Büro arbeiten 80 Beschäftigte."),
        ("Munich", "Am Standort München arbeiten 80 Beschäftigte."),
    ],
)
def test_the_citys_own_sentence_still_counts(city, sentence):
    assert [c.scope for c in headcount.staff_claims(sentence, city)] == ["site"]


def rename(campaign, city):
    campaign.city = campaign.source_city = city
    campaign.save()
    return campaign


def test_another_spelling_of_the_city_finds_the_same_research(campaign, make_site):
    known = report.market_for("Nürnberg", report.read_json(report.ASSUMPTIONS))
    assert report.market_for("Nuremberg", report.read_json(report.ASSUMPTIONS)) == known
    assert overview._forecast("Nuremberg") == overview._forecast("Nürnberg") is not None
    from engines.lead_engine.verification import run_campaign

    make_site("a")
    run = run_campaign(campaign, "research")
    assert overview._campaign(rename(campaign, "Nuremberg"))["run"] == run
    assert report.qualified_so_far("Nuremberg") == report.qualified_so_far("Nürnberg") == 0


def test_another_spelling_adds_no_second_site(campaign, extract, make_site):  # noqa: F811
    site = make_site("hand", address="Teststraße 1")
    Company.objects.filter(pk=site.company_id).update(name="Alpha GmbH")
    Site.objects.filter(pk=site.pk).update(search_city="Nürnberg")
    assert discovery.seed_names("Nuremberg") == ["Alpha GmbH"]
    path = extract((10, 0.01, office("Alpha GmbH")))
    discovery.discover(rename(campaign, "Nuremberg"), path)
    assert Candidate.objects.get().status == Candidate.Status.KNOWN


def test_a_hand_picked_company_in_the_next_town_is_researched(campaign, extract):  # noqa: F811
    path = extract((10, 0.01, office("Someone else", **{"addr:city": "Fürth"})))
    row = {
        "company": "Alpha GmbH", "industry": "technology", "website": HOME, "city": "Fürth",
        "address": "Teststraße 1", "postal_code": "90402", "address_source": HOME + "impressum",
    }  # fmt: skip
    run = import_targets(campaign, [row, {**row, "company": "Far", "address": "Weg 9"}], path)
    near = Candidate.objects.get(name="Alpha GmbH")
    assert (near.status, run.sample["ids"]) == ("nearby_city", [near.candidate_id])
    assert Site.objects.get().city == "Fürth"
    assert run.counts["by_status"]["nearby_city"] == 2


def test_a_delivery_claim_is_found_in_any_spelling_of_the_city(campaign):
    settings = campaign.as_settings()
    _, creatives = copywriter.read_batch(BRIEFS / "pilot.json", settings["offer"]["cta"])
    ad = replace(creatives[0], hook="Frisch gekocht in Nürnberg")
    for city in ("Nürnberg", "Nuremberg"):
        found = copywriter.check_copy(ad, {**settings, "city": city}, set())
        assert any("Frisch gekocht" in reason for reason in found), city


def test_going_back_with_two_campaigns_explains_itself(campaign):
    step = importlib.import_module(
        "discovery.migrations.0002_campaign_candidates_and_research_order"
    )
    run = DiscoveryRun.objects.create(
        campaign=campaign, city="Bremen", region="B", radius_km=5, source={}
    )
    for city in ("Bremen", "Nürnberg"):
        Candidate.objects.create(
            run=run, campaign=campaign, search_city=city, candidate_id="osm-n1", name="Alpha"
        )
    apps = SimpleNamespace(get_model=lambda app, name: Candidate)
    with pytest.raises(RuntimeError, match="osm-n1"):
        step.refuse_shared_candidates(apps, None)


# --- the start page and old requests ---------------------------------------------------------


def test_the_start_page_counts_the_newest_run_and_companies_once(campaign, research):
    from discovery.models import ResearchRank
    from engines.lead_engine.verification import run_campaign

    old, new = run_campaign(campaign, "research"), run_campaign(campaign, "research")
    ResearchRank.objects.create(
        run=old, result=old.results.first(), rank=1, group="ready", points=1, tied=1,
        contact_kind="hr", persona_contact=True, as_of=TODAY,
    )  # fmt: skip
    shown = overview._campaign(campaign)
    assert shown["run"] == new
    assert shown["ready"] == 1
    assert shown["companies"] == new.results.values("site__company").distinct().count()


def test_the_start_page_shows_each_number_only_to_who_may_see_it(client, campaign):
    person = User.objects.create_user("clerk", is_staff=True)
    client.force_login(person)

    def page(*names):
        person.user_permissions.set(Permission.objects.filter(codename__in=names))
        return client.get("/admin/").content.decode()

    assert campaign.version not in page("view_scoreresult")
    assert campaign.version in page("view_scoreresult", "view_campaign", "view_researchrank")
    assert "Simulated bookings" not in page("view_draft", "view_voicecall")
    assert "Simulated bookings" in page("view_draft", "view_voicecall", "view_simulatedbooking")
    assert "Open follow-ups" not in page("view_lead")
    assert "Open follow-ups" in page("view_lead", "view_followuptask")


def test_the_private_admin_never_shows_an_expired_request(admin_client, settings):
    settings.LEAD_KEEP_DAYS = 14
    values = {"name": "Erika Beispiel", "email": "erika@example.org", "headcount": 80}
    old = Lead.objects.create(company="Alt GmbH", submission_key="a" * 32, **values)
    new = Lead.objects.create(company="Neu GmbH", submission_key="b" * 32, **values)
    FollowUpTask.objects.create(lead=old)
    FollowUpTask.objects.create(lead=new)
    Lead.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=15))
    for table in ("lead", "followuptask"):
        page = admin_client.get(reverse(f"admin:inbound_{table}_changelist")).content.decode()
        assert "Neu GmbH" in page and "Alt GmbH" not in page
    assert list(Lead.objects.all()) == [new]


def test_a_click_rate_of_zero_brings_nobody():
    channel = {
        "id": "search", "label": "Search", "budget_share": 1,
        "cost_per_click_eur": {"base": 5}, "clicks_available_per_30_days": {"base": 1000},
        "click_rate": {"base": 0}, "completed_comparison": {"base": 1}, "enquiry": {"base": 1},
        "qualified": {"base": 1},
    }  # fmt: skip
    model = Model(report.read_json(report.ASSUMPTIONS), {"researched": 0, "ready": 0})
    assert model._paid(channel, "base", Decimal(1000)).at_limit == 0
    channel["click_rate"] = {"base": 0.1}
    assert model._paid(channel, "base", Decimal(1000)).at_limit > 0
