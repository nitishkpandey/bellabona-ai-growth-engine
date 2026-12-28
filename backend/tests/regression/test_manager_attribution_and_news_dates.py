"""Defects found by reading the live pilot pages by hand. Company details here are invented."""

import datetime as dt

import pytest

from crm.models import Contact, Site
from engines.lead_engine.decision_makers import executive
from engines.lead_engine.discovery import choose_sample, discover, promote_sample
from engines.lead_engine.enrichment import audit_sample
from engines.lead_engine.extract import page_text
from engines.lead_engine.signals import signals
from integrations.scraping.web import Reply
from tests.integration.test_audit import HOME, PAGES, FakeWeb, audit_of, sampled  # noqa: F401
from tests.integration.test_discovery import extract, office  # noqa: F401
from tests.unit.test_fetcher import URL, build, html  # noqa: F401


def test_invisible_characters_do_not_hide_a_manager():
    text = page_text("<p>vertreten durch die Geschäftsführer:</p><p>\u200d</p><p>Max Beispiel</p>")
    assert executive(text) == ("Max Beispiel", "Geschäftsführer")


@pytest.mark.django_db
def test_manager_of_another_company_is_not_attached(sampled):  # noqa: F811
    other = "<p>Fremde Holding, Wien</p><p>Geschäftsführer: Max Beispiel</p>"
    audit_sample(sampled(), FakeWeb({**PAGES, HOME + "impressum": other}))
    assert Contact.objects.count() == 0
    assert audit_of("Alpha GmbH")["fields"]["decision_maker"] == "unknown"
    assert "legal notice" in audit_of("Alpha GmbH")["review"]


def test_robots_redirect_to_the_new_company_domain_is_followed(build):  # noqa: F811
    web, fetcher = build(
        {
            "https://a.example/robots.txt": Reply(
                301, {"location": "https://new.example2/robots.txt"}, b""
            ),
            "https://new.example2/robots.txt": Reply(200, {}, b"User-agent: *\nDisallow: /secret"),
            URL: html(),
            "https://a.example/secret": html(),
        }
    )
    assert fetcher.get(URL).status == 200
    assert web.visits("https://new.example2/robots.txt") == 1
    from integrations.scraping.web import Skipped

    with pytest.raises(Skipped, match="robots"):
        fetcher.get("https://a.example/secret")


@pytest.mark.parametrize("heading", ["2010 – 2015", "2012", "12.03.2019"])
def test_company_timeline_is_not_current_news(heading):
    text = f"{heading}\nNeue Software eingeführt.\nUmzug in ein neues Büro in Nürnberg."
    assert signals(text, "Nürnberg", "about", dt.date(2026, 12, 27)) == []


@pytest.mark.parametrize("heading", ["2020 – 2026", "2026", "12.03.2019\nAltes.\n01.12.2026"])
def test_current_heading_keeps_the_signal(heading):
    text = f"{heading}\nUmzug in ein neues Büro in Nürnberg."
    assert len(signals(text, "Nürnberg", "about", dt.date(2026, 12, 27))) == 1


@pytest.mark.django_db
def test_agency_like_name_needs_review(campaign, extract):  # noqa: F811
    run = discover(
        campaign,
        extract((10, 0.01, office("Alpha Personalservice GmbH")), (11, 0.02, office("Beta", "B"))),
    )
    choose_sample(run, size=20, seed=1)
    promote_sample(run)
    flags = dict(Site.objects.values_list("site_id", "agency_listing"))
    assert flags == {"osm-n10": None, "osm-n11": False}
