"""Website audit of sampled employers, with the web replaced by fixed pages."""

import csv
import io
import json

import pytest

from crm.models import Contact, Evidence, Site
from discovery.models import Candidate
from engines.lead_engine.discovery import choose_sample, discover, promote_sample
from engines.lead_engine.enrichment import audit_sample, review_csv, summary
from engines.lead_engine.verification import run_campaign
from integrations.scraping.web import Fetcher, Page, Reply, Skipped
from tests.integration.test_discovery import extract, office  # noqa: F401

HOME = "https://alpha.example/"
PAGES = {
    HOME: '<a href="/impressum">Impressum</a><a href="/karriere">Karriere</a>'
    '<a href="/news">News</a><a href="/ueber-uns">Über uns</a>',
    HOME + "impressum": "<p>Teststr. 1</p><p>Geschäftsführerin: Erika Beispiel</p>",
    HOME + "karriere": "<p>Office Manager (m/w/d) in Nürnberg</p>",
    HOME + "news": "<p>Am 15.10.2026 haben wir unser neues Büro in Nürnberg eröffnet.</p>",
    HOME + "ueber-uns": "<p>Am Standort Nürnberg arbeiten 120 Beschäftigte.</p>"
    "<p>Weltweit beschäftigen wir 650 Personen.</p>",
}


class FakeWeb:
    def __init__(self, pages):
        self.pages, self.calls, self.forgotten = pages, [], []

    def forget(self, urls):
        self.forgotten += urls

    def get(self, url):
        self.calls.append(url)
        if url not in self.pages:
            raise Skipped("HTTP 404")
        return Page(url, 200, self.pages[url], 1_798_380_000.0)


@pytest.fixture
def sampled(campaign, extract):  # noqa: F811
    path = extract(
        (10, 0.01, office("Alpha GmbH", website="alpha.example")),
        (11, 0.02, office("Beta GmbH", number="2")),
        (12, 0.03, office("Gamma GmbH", number="3", website="https://gamma.example/")),
    )

    def build():
        run = discover(campaign, path)
        choose_sample(run, size=20, seed=1)
        promote_sample(run)
        return run

    return build


def audit_of(name):
    return Candidate.objects.get(name=name).audit


def test_findings_are_saved_as_unverified_evidence(sampled, campaign):
    audit_sample(sampled(), FakeWeb(PAGES))
    site = Site.objects.get(site_id="osm-n10")
    rows = {(e.field, e.value, e.scope): e for e in site.evidence.all()}
    assert set(rows) == {
        ("listed_address", "Teststraße 1", "site"),
        ("site_staff", "120", "site"),
        ("site_staff", "650", "group"),
        ("public_executive", "Geschäftsführerin", "group"),
        ("signal", "office_or_hr_vacancy", "city"),
        ("signal", "office_opening_or_move", "city"),
    }
    assert {e.confidence for e in rows.values()} == {"reported"}
    assert rows["site_staff", "120", "site"].excerpt == (
        "Am Standort Nürnberg arbeiten 120 Beschäftigte."
    )
    assert str(rows["signal", "office_opening_or_move", "city"].event_date) == "2026-10-15"
    assert (site.site_staff, site.canteen) == (None, "unknown")
    result = run_campaign(campaign, "research").results.get(site_ref="osm-n10")
    assert (result.eligibility, float(result.score), result.qualified) == ("review", 0.0, False)


def test_a_named_manager_is_a_contact_without_authority_and_not_in_evidence(sampled):
    audit_sample(sampled(), FakeWeb(PAGES))
    contact = Contact.objects.get()
    assert (contact.name, contact.lunch_authority) == ("Erika Beispiel", "unconfirmed")
    stored = json.dumps([*Evidence.objects.values_list("value", "excerpt"), audit_of("Alpha GmbH")])
    assert "Erika" not in stored


def test_rerun_adds_nothing(sampled):
    for _ in range(2):
        audit_sample(sampled(), FakeWeb(PAGES))
    assert (Evidence.objects.count(), Contact.objects.count()) == (3 + 6, 1)


def test_missing_and_failing_websites_stay_unknown(sampled):
    audit_sample(sampled(), FakeWeb(PAGES))
    assert audit_of("Beta GmbH")["website"] == "none listed"
    assert audit_of("Gamma GmbH")["website"] == "HTTP 404"
    for name in ("Beta GmbH", "Gamma GmbH"):
        assert set(audit_of(name)["fields"].values()) == {"unknown"}


def test_site_that_forbids_automation_is_left_and_not_used(sampled):
    pages = {
        **PAGES,
        HOME + "impressum": PAGES[HOME + "impressum"]
        + "<p>Automatisiertes Auslesen ist nicht gestattet.</p>",
    }
    web = FakeWeb(pages)
    audit_sample(sampled(), web)
    assert "forbid" in audit_of("Alpha GmbH")["website"]
    assert HOME + "karriere" not in web.calls
    assert Contact.objects.count() == 0
    assert set(Evidence.objects.values_list("field", flat=True)) == {"listed_address"}


def test_contradicting_staff_numbers_are_flagged(sampled, campaign):
    pages = {**PAGES, HOME + "karriere": "<p>Am Standort Nürnberg arbeiten 80 Beschäftigte.</p>"}
    audit_sample(sampled(), FakeWeb(pages))
    assert audit_of("Alpha GmbH")["fields"]["site_staff"] == "conflict"
    result = run_campaign(campaign, "research").results.get(site_ref="osm-n10")
    assert "Sources disagree on staff at this site" in result.eligibility_reasons


def test_review_sheet_and_summary(sampled, campaign):
    Candidate.objects.none()
    run = sampled()
    audit_sample(run, FakeWeb(PAGES))
    Site.objects.filter(site_id="osm-n11").update(address="=1+1")
    scored = run_campaign(campaign, "research")
    rows = list(csv.DictReader(io.StringIO(review_csv(run, scored).lstrip("\ufeff"))))
    assert len(rows) == 3
    alpha = next(r for r in rows if r["company"] == "Alpha GmbH")
    assert alpha["decision_maker"] == "Erika Beispiel"
    assert alpha["lunch_authority"] == "unconfirmed"
    assert "120 (site)" in alpha["staff_found"]
    assert alpha["fully_enriched"] == "no"  # The canteen is still unknown.
    assert next(r for r in rows if r["company"] == "Beta GmbH")["address"] == "'=1+1"
    totals = summary(run)
    assert totals["sample"] == 3
    assert totals["fields_found"]["site_staff"] == 1
    assert totals["fields_found"]["canteen"] == 0
    assert totals["signals_found"] == {"office_or_hr_vacancy": 1, "office_opening_or_move": 1}
    assert "Erika" not in json.dumps(totals)


def test_a_site_that_forbids_reading_later_loses_its_old_findings(sampled, tmp_path):
    run = sampled()
    audit_sample(run, FakeWeb(PAGES))
    site = Site.objects.get(company__name="Alpha GmbH")
    imported = site.evidence.filter(field="signal").first()
    Evidence.objects.filter(pk=imported.pk).update(origin="imported")
    assert site.evidence.filter(origin="read").count() > 2
    notice = PAGES[HOME + "impressum"] + "<p>Automatisiertes Auslesen ist nicht gestattet.</p>"
    audit_sample(run, FakeWeb({**PAGES, HOME + "impressum": notice}))
    assert not site.evidence.filter(origin="read").exists()
    # What a person entered, and a contact, may also come from elsewhere. A person decides.
    assert site.evidence.filter(pk=imported.pk).exists()
    assert "Check 2 records" in audit_of("Alpha GmbH")["review"]


def test_forgetting_a_website_removes_pages_of_earlier_runs(campaign, tmp_path):
    pages = {HOME + name: Reply(200, {"content-type": "text/html"}, b"x") for name in "ab"}
    pages["https://jobs.alpha.example/"] = pages["https://other.example/"] = pages[HOME + "a"]

    def fetcher():
        return Fetcher(
            campaign.later_settings["source_limits"],
            tmp_path / "cache",
            send=lambda url, *_: pages.get(url, Reply(404, {}, b"")),
            sleep=lambda s: None,
            resolve=lambda host: ["93.184.216.34"],
        )

    first = fetcher()
    for url in pages:
        first.get(url)
    fetcher().forget([HOME + "a"])
    left = [json.loads(p.read_text())["url"] for p in (tmp_path / "cache").iterdir()]
    assert left == ["https://other.example/"]
