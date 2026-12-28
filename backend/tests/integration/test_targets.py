"""Targeted list of employers, from file to private results, with the web replaced."""

import csv
import json

import pytest
from django.core.management import CommandError

from crm.models import Company, Contact, Evidence, Site
from discovery.models import Candidate
from engines.lead_engine.enrichment import audit_sample
from engines.lead_engine.targets import TargetProblem, import_targets
from engines.lead_engine.verification import run_campaign
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract, office  # noqa: F401

HOME = "https://alpha.example/"
PAGES = {
    HOME: '<a href="/impressum">Impressum</a><a href="/karriere">Karriere</a>',
    HOME + "impressum": "<p>Alpha GmbH, Teststr. 1</p><p>Geschäftsführer: Max Muster</p>",
    HOME + "karriere": '<a href="/karriere/nuernberg">Standort Nürnberg</a>'
    '<a href="/karriere/benefits">Benefits</a>',
    HOME + "karriere/nuernberg": "<p>Über 80 Mitarbeitende arbeiten in unserem Nürnberger Büro.</p>"
    "<p>Office Manager (m/w/d) Nürnberg</p><p>Erika Beispiel</p><p>HR Manager</p>",
    HOME + "karriere/benefits": "<p>Essenszuschuss</p>",
}


def row(company="Alpha GmbH", address="Teststraße 1", **changes):
    return {
        "company": company,
        "industry": "technology",
        "website": HOME,
        "address": address,
        "postal_code": "90402",
        "city": "Nürnberg",
        "address_source": HOME + "impressum",
        "why": "Test",
        **changes,
    }


@pytest.fixture
def path(extract):  # noqa: F811
    return extract((10, 0.01, office("Someone else")), (11, 0.9, office("Far", number="99")))


def test_targets_become_unverified_research_with_a_distance(campaign, path):
    run = import_targets(campaign, [row(), row("Beta GmbH", "Unbekannt 7")], path)
    alpha, beta = Candidate.objects.order_by("name")
    assert (alpha.candidate_id, alpha.distance_km) == ("target-alpha-gmbh-teststrae-1", 1.11)
    assert beta.distance_km is None
    assert run.sample["ids"] == ["target-alpha-gmbh-teststrae-1", "target-beta-gmbh-unbekannt-7"]
    assert set(Evidence.objects.values_list("confidence", "source_url")) == {
        ("reported", HOME + "impressum")
    }
    result = run_campaign(campaign, "research").results.get(
        site_ref="target-alpha-gmbh-teststrae-1"
    )
    assert (result.eligibility, float(result.score)) == ("review", 0.0)


def test_repeated_import_adds_nothing_and_duplicates_are_reported(campaign, path):
    rows = [row(), row("ALPHA"), row("Alpha GmbH", "Unbekannt 7"), row("Fern AG", "Teststraße 99")]
    for _ in range(2):
        run = import_targets(campaign, rows, path)
    assert run.counts["by_status"] == {"employer": 2, "duplicate": 1, "outside_area": 1}
    assert (Company.objects.count(), Site.objects.count()) == (1, 2)


def test_hand_researched_company_is_reported_as_known(research, path):
    run = import_targets(research, [row("DATEV eG"), row()], path)
    assert run.counts["by_status"] == {"known": 1, "employer": 1}


@pytest.mark.parametrize("change", [{"company": ""}, {"address": ""}, {"address_source": ""}])
def test_incomplete_row_is_refused(campaign, path, change):
    with pytest.raises(TargetProblem, match="Row 1"):
        import_targets(campaign, [row(**change)], path)
    assert Candidate.objects.count() == 0


def test_city_outside_the_extract_is_refused(campaign, path):
    campaign.city = "Hamburg"
    campaign.save()
    with pytest.raises(TargetProblem, match="Hamburg"):
        import_targets(campaign, [row()], path)


def test_deeper_visit_finds_what_the_shallow_one_misses(campaign, path):
    run = import_targets(campaign, [row()], path)
    audit_sample(run, FakeWeb(PAGES))
    assert Candidate.objects.get().audit["fields"]["site_staff"] == "unknown"
    for _ in range(2):
        audit_sample(run, FakeWeb(PAGES), extra_pages=5)
    audit = Candidate.objects.get().audit
    assert audit["fields"]["site_staff"] == "found"
    assert audit["signals"] == ["office_or_hr_vacancy"]
    assert audit["lunch_notes"] == ["meal subsidy"]
    assert audit["buyer_role"] == "HR Manager"
    assert set(Contact.objects.values_list("role", "lunch_authority")) == {
        ("Geschäftsführer", "unconfirmed"),
        ("HR Manager", "unconfirmed"),
    }
    result = run_campaign(campaign, "research").results.get()
    assert float(result.score) == 0
    assert "Beispiel" not in json.dumps(result.evidence, ensure_ascii=False)


def test_only_the_title_of_a_contact_is_kept(campaign, path):
    """A role is copied into rankings that nobody can delete, so nothing else may stand in it."""
    line = "Erika Beispiel, HR Manager, Tel. 0911 123456, erika@alpha.example"
    pages = {k: v.replace("HR Manager</p>", f"</p><p>{line}</p>") for k, v in PAGES.items()}
    assert pages != PAGES
    run = import_targets(campaign, [row()], path)
    audit_sample(run, FakeWeb(pages), extra_pages=5)
    assert Contact.objects.get(name="Erika Beispiel").role == "HR Manager"
    assert Candidate.objects.get().audit["buyer_role"] == "HR Manager"


def test_page_limit_is_respected(campaign, path):
    web = FakeWeb(PAGES)
    audit_sample(import_targets(campaign, [row()], path), web, extra_pages=1)
    assert len(web.calls) == 4


def test_erased_hr_person_is_not_saved_again(campaign, path):
    run = import_targets(campaign, [row()], path)
    audit_sample(run, FakeWeb(PAGES), extra_pages=5)
    Contact.objects.filter(role="HR Manager").delete()
    audit_sample(run, FakeWeb(PAGES), extra_pages=5)
    assert not Contact.objects.filter(role="HR Manager").exists()


def test_command_writes_private_files_and_leaves_the_first_pilot_alone(
    campaign, path, run_command, tmp_path, settings, monkeypatch
):
    settings.VAR_DIR = tmp_path / "var"
    (settings.VAR_DIR / "pilot").mkdir(parents=True)
    (settings.VAR_DIR / "pilot" / "review.csv").write_text("keep")
    monkeypatch.setattr(
        "discovery.management.commands.enrich_targets.Fetcher", lambda *a: FakeWeb(PAGES)
    )
    listed = tmp_path / "targets.csv"
    with listed.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row()))
        writer.writeheader()
        writer.writerow(row())
    folder = settings.VAR_DIR / "pilot_2b"
    run_command("enrich_targets", str(listed), extract=str(path))
    names = {"enriched_employers.csv", "evidence.json", "signals.csv", "summary.json"}
    assert {p.name for p in folder.iterdir()} >= names
    assert all(oct((folder / name).stat().st_mode)[-3:] == "600" for name in names)
    evidence = json.loads((folder / "evidence.json").read_text())
    staff = next(e for e in evidence if e["field"] == "site_staff")
    assert (staff["value"], staff["minimum_only"], staff["scope"]) == ("80", True, "site")
    assert "Beispiel" not in (folder / "evidence.json").read_text()
    assert (settings.VAR_DIR / "pilot" / "review.csv").read_text() == "keep"
    with pytest.raises(CommandError):
        run_command("enrich_targets", str(tmp_path / "missing.csv"), extract=str(path))
