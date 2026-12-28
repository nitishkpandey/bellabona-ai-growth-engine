"""Defects from the adversarial review of the targeted pilot. All companies are invented."""

import datetime as dt

import pytest
from django.core.management import CommandError

from crm.models import Contact, Evidence, Site
from discovery.models import Candidate
from engines.lead_engine.canteen import canteen, meal_notes
from engines.lead_engine.decision_makers import redact
from engines.lead_engine.discovery import choose_sample, discover
from engines.lead_engine.enrichment import audit_sample, review_csv
from engines.lead_engine.headcount import staff_claims
from engines.lead_engine.signals import signals
from engines.lead_engine.targets import import_targets
from engines.lead_engine.verification import run_campaign
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract, office  # noqa: F401
from tests.integration.test_targets import HOME, PAGES, path, row  # noqa: F401

CITY = "Nürnberg"
TODAY = dt.date(2026, 12, 27)


@pytest.mark.parametrize(
    ("text", "scopes"),
    [
        ("Für unseren Kunden suchen wir:\nOffice Manager (m/w/d) Nürnberg", []),
        ("Diese Stelle ist bereits besetzt\nOffice Manager (m/w/d) Nürnberg", []),
        ("Office Manager (m/w/d) Nürnberg\nA\nB\nC\nDiese Stelle ist bereits besetzt", []),
        (
            "Koch (m/w/d)\nDiese Stelle ist bereits besetzt\nOffice Manager (m/w/d) Nürnberg",
            ["city"],
        ),
        ("Office Manager (m/w/d) Berlin\nBuchhalter in Nürnberg", ["unspecified"]),
    ],
)
def test_vacancy_context(text, scopes):
    assert [s.scope for s in signals(text, CITY, "career", TODAY)] == scopes


def test_opening_elsewhere_is_not_local():
    text = "Das Nürnberger Unternehmen eröffnet einen neuen Standort in Berlin."
    assert "city" not in [s.scope for s in signals(text, CITY, "news", TODAY)]


def test_company_named_after_the_city_is_not_a_local_headcount():
    text = "Das Nürnberger Unternehmen beschäftigt 1.200 Mitarbeitende."
    assert [c.scope for c in staff_claims(text, CITY)] == ["group"]


@pytest.mark.parametrize(
    "text",
    [
        "In Nürnberg bieten wir einen Kantinenzuschuss.",
        "In Berlin haben wir eine Kantine, in Nürnberg einen Essenszuschuss.",
    ],
)
def test_subsidy_or_other_city_is_not_a_local_canteen(text):
    assert canteen(text, CITY)[0] == "unknown"
    assert [n.value for n in meal_notes(text, CITY)] == ["meal subsidy"]


@pytest.mark.parametrize(
    "text",
    [
        "„Wir beschäftigen 80 Mitarbeitende“, sagt Geschäftsführer Max Muster.",
        "80 Mitarbeitende in Nürnberg, erklärt Erika Beispiel.",
        "Personalleiterin Dr. Erika Beispiel: 80 Mitarbeitende",
    ],
)
def test_people_are_removed_from_excerpts(text):
    cleaned = redact(text)
    assert "80 Mitarbeitende" in cleaned
    assert not {"Muster", "Beispiel"} & set(cleaned.replace(".", " ").replace(":", " ").split())


@pytest.mark.django_db
class TestTargets:
    def test_supplied_address_survives_an_unhelpful_page(self, campaign, path):  # noqa: F811
        run = import_targets(campaign, [row()], path)
        web = FakeWeb({HOME: '<a href="/impressum">Impressum</a>', HOME + "impressum": "<p>x</p>"})
        audit_sample(run, web)
        assert Evidence.objects.get().field == "listed_address"
        assert "Alpha GmbH" in review_csv(run, run_campaign(campaign, "research"))

    def test_row_order_changes_nothing(self, campaign, path):  # noqa: F811
        rows = [row(), row(address="Unbekannt 7")]
        audit_sample(import_targets(campaign, rows, path), FakeWeb(PAGES), extra_pages=5)
        Contact.objects.all().delete()
        run = import_targets(campaign, rows[::-1], path)
        audit_sample(run, FakeWeb(PAGES), extra_pages=5)
        assert (Site.objects.count(), Contact.objects.count()) == (2, 0)

    def test_unmapped_address_does_not_borrow_another_town(self, campaign, extract):  # noqa: F811
        places = extract((10, 0.5, office("Far", "Hauptstraße", city="Weit")))
        import_targets(campaign, [row(address="Hauptstraße 1")], places)
        assert Candidate.objects.get().distance_km is None

    def test_plain_audit_is_unchanged(self, campaign, path):  # noqa: F811
        pages = {**PAGES, HOME + "karriere": PAGES[HOME + "karriere/nuernberg"] + "Essenszuschuss"}
        audit_sample(import_targets(campaign, [row()], path), FakeWeb(pages))
        assert not Contact.objects.filter(role="HR Manager").exists()
        assert not Evidence.objects.filter(field="meal_note").exists()

    def test_terms_on_a_further_page_are_respected(self, campaign, path):  # noqa: F811
        terms = "<p>Automatisiertes Auslesen ist nicht gestattet.</p>"
        web = FakeWeb({**PAGES, HOME + "karriere/benefits": terms})
        audit_sample(import_targets(campaign, [row()], path), web, extra_pages=5)
        assert "forbid" in Candidate.objects.get().audit["website"]
        assert HOME in web.forgotten

    def test_random_audit_ignores_the_target_list(self, campaign, path, run_command):  # noqa: F811
        choose_sample(discover(campaign, path), size=1, seed=1)
        import_targets(campaign, [row()], path)
        with pytest.raises(CommandError, match="STOP"):
            _run_until_visit(run_command)


def _run_until_visit(run_command):
    """The first pilot's command must get as far as its own sample, and no website is read."""
    from unittest.mock import patch

    target = "discovery.management.commands.audit_sample.audit_sample"

    def stop(run, fetcher):
        assert run.sample["ids"] == ["osm-n10"]
        raise CommandError("STOP")

    with patch(target, stop):
        run_command("audit_sample")


@pytest.mark.parametrize("folder", ["pilot", "Pilot", "..", ".", "cache", "a/../pilot"])
def test_reserved_folders_are_refused(folder, campaign, run_command):
    with pytest.raises(CommandError, match="folder"):
        run_command("enrich_targets", "x.csv", folder=folder)
