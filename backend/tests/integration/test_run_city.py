"""One command from an empty city to a ranked list, drafts and a list of gaps. No real website."""

import csv
import io
import json
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.exceptions import ValidationError
from django.core.management import CommandError

from crm.forms import follow_city
from crm.models import CampaignRun, Evidence, Site
from discovery.models import Candidate, DiscoveryRun
from integrations.search.openstreetmap import region_slug
from outreach.management.commands import run_city
from outreach.models import Draft
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract, office  # noqa: F401

HOME = "https://alpha.example/"
PAGES = {
    HOME: '<a href="/karriere">Karriere</a><a href="/standort">Standort</a>',
    HOME + "karriere": "<p>Erika Beispiel, Office Managerin</p>",
    HOME + "standort": "<p>Alpha GmbH, Teststraße 1, 90402 Nürnberg</p>"
    "<p>An unserem Standort Teststraße 1 in Nürnberg arbeiten 120 Beschäftigte.</p>",
}


@pytest.fixture
def city(settings, tmp_path, campaign, extract, run_command, monkeypatch):  # noqa: F811
    settings.VAR_DIR = tmp_path
    web = FakeWeb(PAGES)
    monkeypatch.setattr(run_city, "Fetcher", lambda limits, folder: web)
    path = extract(
        (10, 0.01, office("Alpha GmbH", kind="it", website="alpha.example")),
        (11, 0.02, office("Beta GmbH", number="2")),
        (12, 0.03, office("Gamma GmbH", number="3", website="https://gamma.example/")),
    )

    def run(folder="city", **options):
        text = run_command("run_city", file=str(path), folder=folder, **options)
        return text, tmp_path / (folder or "")

    run.web = web
    return run


def table(path):
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))


def test_one_command_ranks_drafts_and_names_the_gaps(city):
    text, folder = city()
    ranking = table(folder / "research_ranking.csv")
    assert [r["company"] for r in ranking] == ["Alpha GmbH", "Beta GmbH", "Gamma GmbH"]
    assert [r["group"] for r in ranking] == ["ready", "incomplete", "incomplete"]
    assert (ranking[0]["staff"], ranking[0]["kind"]) == ("120", "office management")
    drafts = table(folder / "sequences.csv")
    assert {r["company"] for r in drafts} == {"Alpha GmbH"} and len(drafts) == 6
    assert {(r["use"], r["outbound_allowed"], r["status"]) for r in drafts} == {
        ("internal preview", "no", "pending")
    }
    report = json.loads((folder / "summary.json").read_text())
    assert report["city"] == "Nürnberg"
    assert report["drafts"] == {"wanted": 10, "employers": 1, "shortfall": 9, "messages": 6}
    assert report["gaps"]["site headcount"] == 2 and report["gaps"]["industry"] == 2
    assert report["websites"] == {"read": 1, "none listed": 1, "HTTP 404": 1}
    assert "Shortfall: 9" in text and "site headcount: 2" in text
    assert "Beispiel" not in text + json.dumps(report)
    assert all(p.stat().st_mode & 0o077 == 0 for p in [folder, *folder.iterdir()])


def test_everything_stays_an_unverified_estimate(city):
    text, _ = city()
    run = CampaignRun.objects.get()
    assert {r.qualified for r in run.results.all()} == {False}
    assert set(Evidence.objects.values_list("confidence", flat=True)) == {"reported"}
    assert "estimated research order, not verified" in text
    # The reader's own findings stay replaceable, they did not become a person's import.
    assert Evidence.objects.filter(field="site_staff").get().origin == "read"


def test_a_second_run_adds_nothing_and_follows_changed_pages(city):
    city()
    before = Site.objects.count(), Evidence.objects.count(), Draft.objects.count()
    city("again")
    assert (Site.objects.count(), Evidence.objects.count(), Draft.objects.count()) == before
    city.web.pages = {**PAGES, HOME + "standort": "<p>Alpha GmbH, Teststraße 1</p>"}
    _, folder = city("changed")
    assert table(folder / "research_ranking.csv")[0]["group"] == "incomplete"
    assert json.loads((folder / "summary.json").read_text())["drafts"]["employers"] == 0


def test_the_facts_can_be_ranked_again_by_hand(city, run_command, tmp_path):
    _, folder = city()
    run_command("rank_research", str(folder / "facts.csv"), folder="by-hand")
    first, second = folder / "research_ranking.csv", tmp_path / "by-hand/research_ranking.csv"
    assert first.read_text() == second.read_text()


def test_problems_are_found_before_anything_is_read(city, campaign, tmp_path):
    (tmp_path / "used").mkdir()
    for folder in ("used", "../x", "UPPER"):
        with pytest.raises(CommandError, match="folder"):
            city(folder)
    campaign.city = "Fürth"
    campaign.save()
    with pytest.raises(CommandError, match="No data source covers"):
        city("other")
    campaign.city = campaign.source_city
    limits = campaign.later_settings.pop("source_limits")
    campaign.save()
    with pytest.raises(CommandError, match="source_limits"):
        city("other")
    campaign.later_settings["source_limits"] = limits
    known = campaign.later_settings.get("outreach", {})
    campaign.later_settings["outreach"] = {**known, "signal_max_age_days": "30"}
    campaign.save()
    with pytest.raises(CommandError, match="signal_max_age_days"):
        city("other")
    campaign.later_settings["outreach"] = known
    campaign.locale, locale = "en-GB", campaign.locale
    campaign.save()
    with pytest.raises(CommandError, match="en-GB"):
        city("other")
    campaign.locale, campaign.persona = locale, "Astronaut"
    campaign.save()
    with pytest.raises(CommandError, match="Astronaut"):
        city("other")
    assert (city.web.calls, DiscoveryRun.objects.count()) == ([], 0)


def test_a_city_without_usable_companies_says_so(city, run_command, extract):  # noqa: F811
    path = extract((10, 0.01, office("Shop", office="travel_agent")), name="empty")
    text = run_command("run_city", file=str(path), folder="none")
    assert "Shortfall: 10" in text
    assert Draft.objects.count() == 0


@pytest.mark.parametrize("damaged", ["map", "record", "record_list"])
def test_a_damaged_extract_is_named_and_leaves_nothing(city, run_command, extract, damaged):  # noqa: F811
    path = extract((10, 0.01, office("Alpha GmbH")), name="broken")
    record = path.with_name(path.name + ".source.json")
    if damaged == "map":
        path.write_text("<osm version='0.6'><node id='1'", encoding="utf-8")
    else:
        record.write_text("{" if damaged == "record" else "[1]", encoding="utf-8")
    with pytest.raises(CommandError, match="broken"):
        run_command("run_city", file=str(path), folder="city")
    assert DiscoveryRun.objects.count() == 0


@pytest.fixture
def many(run_command, extract, tmp_path, monkeypatch, settings, campaign):  # noqa: F811
    """A city with one good company among many without a website, and one in the next town."""
    settings.VAR_DIR = tmp_path
    rows = [
        (100 + n, n / 1000, office(f"Leer {n} GmbH", number=str(n), kind="it"))
        for n in range(1, 30)
    ]
    rows.append((10, 0.05, office("Alpha GmbH", kind="it", website="alpha.example")))
    rows.append((9, 0.06, office("Delta GmbH", city="Fürth", kind="it", website="delta.example")))
    pages = dict(PAGES)
    for url, page in PAGES.items():
        text = page.replace("Alpha", "Delta").replace("Nürnberg", "Fürth")
        pages[url.replace("alpha", "delta")] = text.replace("Erika", "Emma")
    web = FakeWeb(pages)
    monkeypatch.setattr(run_city, "Fetcher", lambda limits, folder: web)

    def run(**options):
        options = {"file": str(extract(*rows)), "folder": "many", **options}
        text = run_command("run_city", **options)
        return text, json.loads((tmp_path / options["folder"] / "summary.json").read_text())

    run.web = web
    return run


def test_companies_with_a_website_come_first_and_the_radius_counts(many):
    _, report = many(sample=2)
    assert report["websites"] == {"read": 2}
    assert report["drafts"]["employers"] == 2  # One in the city, one in the next town.


def test_reading_stops_once_enough_companies_are_ready(many, monkeypatch):
    monkeypatch.setattr(run_city, "STEP", 1)
    _, report = many(sample=30, limit=1)
    assert (report["companies_researched"], report["drafts"]["shortfall"]) == (1, 0)
    _, report = many(sample=4, limit=10, folder="more")
    assert report["companies_researched"] == 4


def test_an_excluded_company_does_not_stop_the_reading_early(many, monkeypatch):
    many(sample=1)
    first = Site.objects.get(evidence__field="site_staff")
    Site.objects.filter(pk=first.pk).update(agency_listing=True)  # A person said so.
    monkeypatch.setattr(run_city, "STEP", 1)
    _, report = many(sample=4, limit=1, folder="more")
    assert (report["drafts"]["employers"], report["drafts"]["shortfall"]) == (1, 0)


def test_a_city_whose_websites_all_fail_is_a_failure(many, tmp_path):
    many.web.pages = {}
    with pytest.raises(CommandError, match="None of the 2 websites could be read"):
        many(sample=2)
    assert (tmp_path / "many/summary.json").exists()


def test_what_was_read_before_an_interruption_is_kept(many, monkeypatch):
    from engines.lead_engine import enrichment

    record, seen = enrichment._record, []

    def once(item, *rest):
        if seen:
            raise KeyboardInterrupt
        seen.append(item)
        record(item, *rest)

    monkeypatch.setattr(enrichment, "_record", once)
    with pytest.raises(KeyboardInterrupt):
        many(sample=2)
    assert Evidence.objects.filter(field="site_staff").count() == 1


def test_one_unusable_value_does_not_stop_the_city(many):
    many(sample=2)
    site = Site.objects.get(site_id="osm-n10")
    Evidence.objects.create(
        site=site, field="city_staff_band", value="2025-120", scope="city", confidence="reported",
        source_url=HOME, checked_on="2026-12-28",
    )  # fmt: skip
    text, report = many(sample=2, folder="again")
    assert report["drafts"]["employers"] == 2
    assert "osm-n10, site_staff" in text


def test_another_persona_finds_its_contact_in_the_same_database(many, campaign):
    home = "https://alpha.example/"
    many.web.pages[home + "karriere"] += "<p>Max Muster, Finanzleiter</p>"
    many(sample=2)
    contacts = Site.objects.get(site_id="osm-n10").company.contacts
    assert set(contacts.values_list("role", flat=True)) == {"Office Managerin"}
    campaign.persona = "CFO"
    campaign.save()
    _, report = many(sample=2, folder="cfo")
    assert "Finanzleiter" in contacts.values_list("role", flat=True)
    assert report["drafts"]["employers"] == 2  # The other one is written to the role.
    assert report["no_known_contact_for_persona"] == 1
    contacts.get(role="Finanzleiter").delete()
    many(sample=2, folder="erased")
    assert "Finanzleiter" not in contacts.values_list("role", flat=True)


def test_a_hand_picked_list_replaces_the_search(many, tmp_path):
    path = tmp_path / "list.csv"
    path.write_text(
        "company,industry,website,address,city,address_source\n"
        f"Alpha GmbH,technology,{HOME},Teststraße 1,Nürnberg,{HOME}standort\n"
    )
    _, report = many(companies=str(path))
    assert (report["companies_researched"], report["drafts"]["employers"]) == (1, 1)


def test_a_hand_picked_company_that_is_left_out_is_named_with_the_reason(many, tmp_path):
    path = tmp_path / "list.csv"
    path.write_text(
        "company,industry,website,address,city,address_source\n"
        f"Alpha GmbH,technology,{HOME},Teststraße 1,Nürnberg,{HOME}standort\n"
        f"Omega GmbH,technology,{HOME},Nirgendwo 1,Fürth,{HOME}standort\n"
    )
    text, _ = many(companies=str(path))
    assert "Not read: Omega GmbH: In another town, and its distance is unknown" in text


def test_the_single_email_follows_the_research_order(many, run_command):
    many(sample=2)
    best = CampaignRun.objects.get().research_ranks.get(rank=1).result.company_name
    assert best in run_command("draft_email")


def test_a_later_ban_in_robots_txt_removes_what_was_read(many):
    from integrations.scraping.web import Forbidden

    many(sample=2)
    assert Evidence.objects.filter(origin="read", site__site_id="osm-n10").exists()
    get = many.web.get

    def banned(url):
        if "alpha" in url:
            raise Forbidden("Disallowed by robots.txt")
        return get(url)

    many.web.get = banned
    many(sample=2, folder="banned")
    left = Evidence.objects.filter(site__site_id="osm-n10")
    assert set(left.values_list("field", flat=True)) == {"listed_address"}


def test_another_city_needs_only_its_name(city, campaign):
    """The table brings region and map. The campaign follows once the research is saved."""
    campaign.city = campaign.source_city = "Bremen"
    campaign.region = campaign.source_region = "Bremen"
    campaign.save()
    _, folder = city(city="Nuremberg")
    campaign.refresh_from_db()
    assert (campaign.city, campaign.region) == ("Nürnberg", "Mittelfranken")
    assert (campaign.source_city, campaign.source_region) == ("Nürnberg", "Mittelfranken")
    assert campaign.regional_extract.endswith("/bayern/mittelfranken.html")
    assert json.loads((folder / "summary.json").read_text())["drafts"]["employers"] == 1
    assert CampaignRun.objects.get().settings["city"] == "Nürnberg"


def test_a_city_that_fails_leaves_the_campaign_as_it_was(city, campaign):
    before = type(campaign).objects.values().get(pk=campaign.pk)
    with pytest.raises(CommandError, match="cities.json"):
        city(city="Atlantis")
    with pytest.raises(CommandError, match="extract covers mittelfranken"):
        city(city="München")  # The map in this test is that of another region.
    assert type(campaign).objects.values().get(pk=campaign.pk) == before


def test_every_city_of_the_table_fits_its_map(settings):
    table = json.loads((settings.CAMPAIGNS_DIR / "cities.json").read_text(encoding="utf-8"))
    for name, area in table.items():
        assert region_slug(area["region"]) == area["map"].rsplit("/", 1)[-1], name


def unread(city, monkeypatch):
    city.web.pages = {}


def no_disk(city, monkeypatch):
    def full(*_):
        raise OSError("No space left")

    monkeypatch.setattr(run_city, "_write_private", full)


def no_draft(city, monkeypatch):
    def refuse(*_, **__):
        raise ValidationError("No draft")

    monkeypatch.setattr(run_city, "create_sequences", refuse)


@pytest.mark.parametrize("trouble", [unread, no_disk, no_draft])
def test_a_city_that_fails_late_also_leaves_the_campaign(city, campaign, monkeypatch, trouble):
    campaign.city = campaign.source_city = "Bremen"
    campaign.region = campaign.source_region = "Bremen"
    campaign.save()
    trouble(city, monkeypatch)
    with pytest.raises(CommandError):
        city(city="Nürnberg")
    campaign.refresh_from_db()
    assert (campaign.city, campaign.region) == ("Bremen", "Bremen")
    assert not CampaignRun.objects.exists()


def test_the_map_follows_when_the_city_is_changed_on_the_dashboard(city, campaign):
    city(city="Nürnberg")
    campaign.refresh_from_db()
    home = campaign.regional_extract
    campaign.city = campaign.source_city = "Bremen"
    campaign.region = campaign.source_region = "Bremen"
    campaign.regional_extract = "https://download.geofabrik.de/europe/germany/bremen.html"
    campaign.save()

    campaign.city = "Nürnberg"
    form: Any = SimpleNamespace(instance=campaign, changed_data=["city"])
    assert follow_city(form) and campaign.regional_extract == home


@pytest.fixture
def web():
    names = [f"firma{n}" for n in range(10)]
    return FakeWeb({f"https://{name}.example/": f"<p>{name.title()} GmbH</p>" for name in names})


@pytest.fixture
def ten(run_command, extract, tmp_path, monkeypatch, settings, campaign, web):  # noqa: F811
    """Ten companies with a website each, read three at a time."""
    settings.VAR_DIR = tmp_path
    rows = [
        (50 + n, n / 1000, office(f"Firma{n} GmbH", number=str(n + 1), kind="it", website=address))
        for n, address in enumerate(web.pages)
    ]
    monkeypatch.setattr(run_city, "Fetcher", lambda limits, folder: web)
    path = extract(*rows)

    def run(folder, **options) -> set[str]:
        """The homepages this run asked for."""
        before = len(web.calls)
        run_command("run_city", file=str(path), folder=folder, sample=3, **options)
        return {url for url in web.calls[before:] if url.count("/") == 3}

    return run


def test_a_repeated_run_goes_on_with_companies_it_has_not_read(ten):
    runs = [ten(f"week-{n}") for n in range(4)]
    assert [len(r) for r in runs] == [3, 3, 3, 3]
    assert len(set().union(*runs[:3])) == 9
    # One was left. After that the ones read longest ago come round again.
    assert len(runs[3] - set().union(*runs[:3])) == 1
    assert len(runs[3] & runs[0]) == 2
    assert Site.objects.filter(data_class="research").count() == 10


def test_a_website_that_failed_waits_until_the_others_were_read(ten, web):
    pages, web.pages = web.pages, {}
    with pytest.raises(CommandError, match="could be read"):
        ten("failed")
    failed = {url for url in web.calls if url.count("/") == 3}
    web.pages = pages
    assert not failed & (ten("one") | ten("two"))
    assert failed & (ten("three") | ten("four"))


def test_another_persona_starts_with_the_most_promising_companies_again(ten, campaign):
    """What was read for HR was not searched for a finance contact."""
    before, first = campaign.persona, ten("hr")
    campaign.persona = "CFO"
    campaign.save()
    assert ten("cfo") == first
    campaign.persona = before
    campaign.save()
    assert not ten("hr-again") & first  # It goes on where it was.


def test_a_place_read_before_dates_were_kept_waits_behind_the_unread(ten):
    """Its persona is unknown, so it still comes before one that was read for this persona."""
    first = ten("old")
    for item in Candidate.objects.exclude(audit={}):
        del item.audit["read"]
        item.save()
    assert not first & (ten("one") | ten("two"))
    assert first & ten("three")


def test_each_step_and_failure_is_logged_without_names_of_people(city, campaign, caplog):
    caplog.set_level("INFO")
    city()
    log = "\n".join(record.getMessage() for record in caplog.records)
    assert f"City run started: Nürnberg, {campaign.persona}, var/city" in log
    assert "3 employers to research, 3 of them never read" in log
    assert "Not read: osm-n12: HTTP 404" in log
    assert "Step 1 of 1: 1 of 3 websites read" in log
    assert "City run finished" in log and "Beispiel" not in log


def test_a_failed_run_says_in_the_log_where_it_stopped(many, caplog):
    many.web.pages = {}
    with pytest.raises(CommandError):
        many(sample=2)
    (failure,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert "City run failed" in failure.getMessage()
    assert "None of the 2 websites could be read" in failure.getMessage()


def test_an_unexpected_error_is_logged_with_its_cause(city, caplog, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(run_city, "audit_sample", broken)
    with pytest.raises(RuntimeError):
        city()
    (failure,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert "while reading websites" in failure.getMessage() and failure.exc_info


def test_without_a_folder_each_run_gets_its_own(city, tmp_path):
    """So that a schedule can repeat the same command."""
    city(None)
    city(None)
    assert len(list(tmp_path.glob("city-20*/summary.json"))) == 2


def test_a_hand_picked_company_is_not_named_in_the_log(many, tmp_path, caplog):
    """Its identifier is made of its name, which can be that of a person."""
    listed = tmp_path / "targets.csv"
    listed.write_text(
        "company,industry,website,address,city,address_source\n"
        f"Alpha GmbH,technology,{HOME},Teststraße 1,Nürnberg,{HOME}standort\n"
    )
    caplog.set_level("INFO")
    many.web.pages = {}
    with pytest.raises(CommandError):
        many(companies=str(listed))
    log = "\n".join(record.getMessage() for record in caplog.records)
    assert "Not read: hand-picked company 1: HTTP 404" in log
    assert "alpha" not in log.lower()


def test_every_ready_company_gets_its_drafts(many, monkeypatch):
    """Otherwise a new run for a researched city would show fewer drafts than the one before."""
    many(sample=2)
    monkeypatch.setattr(run_city, "STEP", 1)
    _, report = many(sample=2, limit=1, folder="again")
    assert report["drafts"] == {"wanted": 1, "employers": 2, "shortfall": 0, "messages": 12}
