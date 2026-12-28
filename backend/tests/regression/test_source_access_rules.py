"""Defects from the security and adversarial reviews of milestone 2A. All failed first."""

import json

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError
from django.urls import reverse

from crm.models import Contact, Evidence, Site
from discovery.models import Candidate, DiscoveryRun
from engines.lead_engine.canteen import canteen
from engines.lead_engine.discovery import choose_sample, discover, promote_sample
from engines.lead_engine.enrichment import audit_sample, summary
from engines.lead_engine.headcount import staff_claims
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine.personalisation import create_email_draft
from integrations.scraping.web import Reply, Skipped, base_domain
from tests.integration.test_audit import HOME, PAGES, FakeWeb, audit_of, sampled  # noqa: F401
from tests.integration.test_discovery import extract, office  # noqa: F401
from tests.unit.test_fetcher import URL, build, html  # noqa: F401

CITY = "Nürnberg"
ROBOTS = "https://a.example/robots.txt"

# --- website access ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rules", "allowed"),
    [
        (b"\xef\xbb\xbfUser-agent: *\nDisallow: /x", False),
        (b"User-agent: *\nDisallow: /*", False),
        (b"User-agent: *\nDisallow: /*x$", False),
        (b"User-agent: *\nAllow: /\nDisallow: /x", False),
        (b"User-agent: *\nDisallow: /\nAllow: /x", True),
        (b"User-agent: *\nDisallow: /y$", True),
        (b"User-agent: *\nDisallow:", True),
        (b"User-agent: other\nDisallow: /\n\nUser-agent: *\nAllow: /", True),
        (b"User-agent: one\nUser-agent: *\nDisallow: /x", False),
        (b"User-agent: *\nAllow: /\nUser-agent: case-study-research-bot\nDisallow: /x", False),
        (b"User-agent: *\nDisallow: /a\n\nUser-agent: *\nDisallow: /x", False),
        (b"User-agent: * # all\nDisallow: /x # private", False),
    ],
)
def test_robots_rules(rules, allowed, build):  # noqa: F811
    web, fetcher = build({ROBOTS: Reply(200, {}, rules), URL: html()})
    if allowed:
        assert fetcher.get(URL).status == 200
    else:
        with pytest.raises(Skipped, match="robots"):
            fetcher.get(URL)
        assert web.visits(URL) == 0


@pytest.mark.parametrize("host", ["www.linkedin.com.", "WWW.LinkedIn.com", "www.ｌinkedin.com"])
def test_excluded_host_spelling_variants(host, build):  # noqa: F811
    web, fetcher = build({})
    with pytest.raises(Skipped, match="excluded"):
        fetcher.get(f"https://{host}/")
    assert web.calls == []
    assert base_domain("https://firm.de./") == "firm.de"


@pytest.mark.parametrize("target", ["http://[bad", "https://a.example/" + "y" * 600])
def test_hostile_redirect_is_skipped(target, build):  # noqa: F811
    _, fetcher = build({URL: Reply(302, {"location": target}, b"")})
    with pytest.raises(Skipped):
        fetcher.get(URL)


def test_address_with_spaces_and_umlauts_is_encoded(build):  # noqa: F811
    good = "https://a.example/%C3%9Cber%20uns.html"
    _, fetcher = build({good: html()})
    assert fetcher.get("https://a.example/Über uns.html").url == good
    assert fetcher.get(good).url == good


def test_request_goes_to_the_address_that_was_checked(build):  # noqa: F811
    web, fetcher = build({URL: html()})
    fetcher.get(URL)
    assert set(web.addresses) == {"93.184.216.34"}


def test_robots_redirect_cannot_reach_a_blocked_domain(build):  # noqa: F811
    web, fetcher = build(
        {
            "https://b.example2/": Reply(403, {}, b""),
            ROBOTS: Reply(301, {"location": "https://b.example2/robots.txt"}, b""),
        }
    )
    with pytest.raises(Skipped):
        fetcher.get("https://b.example2/")
    calls = len([c for c in web.calls if "b.example2" in c[0]])
    with pytest.raises(Skipped, match="403"):
        fetcher.get(URL)
    assert len([c for c in web.calls if "b.example2" in c[0]]) == calls


def test_cached_pages_can_be_forgotten_and_expire_at_start(build, tmp_path):  # noqa: F811
    web, fetcher = build({URL: html()})
    fetcher.get(URL)
    fetcher.forget([URL])
    assert list((tmp_path / "cache").iterdir()) == []
    fetcher.get(URL)
    web.now += 25 * 3600
    fetcher.purge_expired()
    assert list((tmp_path / "cache").iterdir()) == []


# --- extraction ----------------------------------------------------------------------------


def test_negative_canteen_forms_and_years():
    assert canteen("Wir haben in Nürnberg kein Betriebsrestaurant.", CITY)[0] == "no"
    assert staff_claims("Im Jahr 2025 haben Mitarbeiter in Nürnberg gespendet.", CITY) == []
    assert [c.value for c in staff_claims("In Nürnberg sind 2000 Mitarbeiter.", CITY)] == [2000]


# --- audit ---------------------------------------------------------------------------------


@pytest.mark.django_db
class TestAudit:
    def test_names_in_excerpts_never_reach_frozen_results(self, sampled, campaign):  # noqa: F811
        page = "<p>Max Beispiel, Teststraße 1, Nürnberg</p><p>Alpha GmbH</p>"
        news = "<p>Max Beispiel eröffnet das neue Büro in Nürnberg.</p>"
        audit_sample(sampled(), FakeWeb({**PAGES, HOME + "impressum": page, HOME + "news": news}))
        result = run_campaign(campaign, "research").results.get(site_ref="osm-n10")
        assert "Beispiel" not in json.dumps(result.evidence, ensure_ascii=False)
        draft, _ = create_email_draft(result)
        assert "Beispiel" not in json.dumps(draft.provenance, ensure_ascii=False)
        rows = Evidence.objects.filter(field="listed_address")
        assert not [e for e in rows if "Beispiel" in e.excerpt]

    def test_unsaveable_page_does_not_stop_the_others(self, sampled, monkeypatch):  # noqa: F811
        from django.core.exceptions import ValidationError

        from engines.lead_engine import enrichment

        real = enrichment._save_findings

        def fail_once(site, visit, *args):
            if site.site_id == "osm-n10":
                raise ValidationError("bad")
            return real(site, visit, *args)

        monkeypatch.setattr(enrichment, "_save_findings", fail_once)
        audit_sample(sampled(), FakeWeb(PAGES))
        assert "could not be saved" in audit_of("Alpha GmbH")["website"]
        assert audit_of("Beta GmbH")["website"] == "none listed"

    def test_rerun_respects_a_correction_and_an_erased_person(self, sampled, campaign):  # noqa: F811
        run = sampled()
        audit_sample(run, FakeWeb(PAGES))
        row = Evidence.objects.get(field="site_staff", scope="site")
        row.value, row.confidence = "130", "verified"
        row.save()
        Site.objects.filter(site_id="osm-n10").update(site_staff=130)
        Contact.objects.all().delete()
        audit_sample(run, FakeWeb(PAGES))
        result = run_campaign(campaign, "research").results.get(site_ref="osm-n10")
        assert (result.site_staff, float(result.score)) == (130, 20.0)
        assert Contact.objects.count() == 0

    def test_failed_visit_reports_no_current_signals(self, sampled):  # noqa: F811
        run = sampled()
        audit_sample(run, FakeWeb(PAGES))
        audit_sample(run, FakeWeb({}))
        assert set(summary(run)["signals_found"].values()) == {0}

    def test_refused_site_leaves_nothing_in_the_cache(self, sampled):  # noqa: F811
        terms = "<p>Automatisiertes Auslesen ist nicht gestattet.</p>"
        web = FakeWeb({**PAGES, HOME + "impressum": terms})
        audit_sample(sampled(), web)
        assert set(web.forgotten) == {HOME, HOME + "impressum"}

    def test_site_and_city_figures_are_not_a_conflict(self, sampled):  # noqa: F811
        both = "<p>In Nürnberg arbeiten 200 Beschäftigte.</p>"
        audit_sample(sampled(), FakeWeb({**PAGES, HOME + "news": both}))
        assert audit_of("Alpha GmbH")["fields"]["site_staff"] == "found"


# --- discovery -----------------------------------------------------------------------------


@pytest.mark.parametrize("names", [("Meier", "Meier GmbH", "Meier AG")])
def test_employer_count_does_not_depend_on_row_order(names, campaign, extract):  # noqa: F811
    totals = set()
    for order, label in ((names, "a"), (names[::-1], "b")):
        rows = [(i, i / 1000, office(n, street=f"Weg{n}")) for i, n in enumerate(order, start=9)]
        run = discover(campaign, extract(*rows, name=label))
        choose_sample(run, size=20, seed=1)
        totals.add((run.counts["distinct_employers"], run.sample["population"]))
    assert totals == {(3, 3)}
    assert len({s.company_id for s in promote_sample(run)}) == 3


def test_trailing_space_in_the_source_is_harmless(campaign, extract):  # noqa: F811
    run = discover(campaign, extract((10, 0.01, office("Alpha GmbH", number="1 "))))
    choose_sample(run, size=20, seed=1)
    for _ in range(2):
        promote_sample(run)
    assert Site.objects.get().address == "Teststraße 1"


def test_a_sample_is_not_taken_over_by_another_campaign(
    campaign, extract, run_command, settings, tmp_path  # noqa: F811
):  # fmt: skip
    """Until Milestone 2G the second campaign took the places, and this was an error."""
    settings.VAR_DIR = tmp_path
    path = extract((10, 0.01, office("Alpha GmbH")))
    first = discover(campaign, path)
    choose_sample(first, size=20, seed=1)
    other = type(campaign).objects.get(pk=campaign.pk)
    other.pk, other.version = None, "other"
    other._state.adding = True
    other.save()
    discover(other, path)
    run_command("audit_sample", campaign=campaign.version)
    assert [c.audit["website"] for c in Candidate.objects.filter(run=first)] == ["none listed"]
    assert [c.audit for c in Candidate.objects.exclude(run=first)] == [{}]


def test_an_incomplete_sample_is_an_error(campaign, extract, run_command):  # noqa: F811
    path = extract((10, 0.01, office("Alpha GmbH")), (11, 0.02, office("Beta GmbH", number="2")))
    run = discover(campaign, path)
    choose_sample(run, size=20, seed=1)
    run.candidates.get(candidate_id="osm-n11").delete()
    with pytest.raises(CommandError, match="discover again"):
        run_command("audit_sample", campaign=campaign.version)


def test_unscorable_city_stops_before_reading_websites(campaign, extract, run_command):  # noqa: F811
    path = extract((10, 0.01, office("Alpha GmbH", city="Erlangen")), city="Erlangen")
    campaign.city = "Erlangen"
    campaign.save()
    choose_sample(discover(campaign, path), size=20, seed=1)
    with pytest.raises(CommandError, match="No data source covers"):
        run_command("audit_sample")
    assert Candidate.objects.get().audit == {}
    assert DiscoveryRun.objects.count() == 1


# --- draft review --------------------------------------------------------------------------


def test_stale_page_cannot_overwrite_a_colleagues_edit(admin_client, research):
    draft, _ = create_email_draft(run_campaign(research, "research").results.first())
    url = reverse("admin:outreach_draft_change", args=[draft.pk])
    form = admin_client.get(url).context["adminform"].form
    stale = {name: form[name].value() for name in form.fields}
    draft.body = "Text einer Kollegin?"
    draft.save()
    for button in ("_approve", "_save"):
        response = admin_client.post(url, {**stale, button: "1"})
        assert response.status_code == 200
        assert "changed in the meantime" in response.content.decode()
    draft.refresh_from_db()
    assert (draft.body, draft.status) == ("Text einer Kollegin?", "pending")
    assert get_user_model().objects.count() == 1
