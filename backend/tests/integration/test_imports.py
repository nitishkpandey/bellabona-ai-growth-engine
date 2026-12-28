import csv
import json

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command

from crm.models import Campaign, Company, Contact, Evidence, Site
from engines.lead_engine.verification import run_campaign

SITES = settings.CAMPAIGNS_DIR / "sites.example.csv"
DEVELOPMENT = settings.TEST_DATA_DIR / "development.json"


def snapshot():
    return {
        model.__name__: list(model.objects.order_by("pk").values())
        for model in (Company, Site, Evidence, Contact)
    }


def rewrite_csv(tmp_path, change):
    with SITES.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    rows = change(rows) or rows
    path = tmp_path / "sites.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


def test_campaign_round_trips_every_setting(campaign, config):
    assert campaign.as_settings() == config


def test_campaign_reimport_keeps_admin_edits_unless_told(db, run_command):
    path = str(settings.CAMPAIGNS_DIR / "campaign.json")
    run_command("import_campaign", path)
    campaign = Campaign.objects.get()
    assert "unchanged" in run_command("import_campaign", path)
    campaign.min_employees_at_site = 200
    campaign.save()
    with pytest.raises(CommandError, match="--update"):
        call_command("import_campaign", path)
    campaign.refresh_from_db()
    assert campaign.min_employees_at_site == 200
    run_command("import_campaign", path, update=True)
    campaign.refresh_from_db()
    assert campaign.min_employees_at_site == 50
    assert Campaign.objects.count() == 1


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "live"},
        {
            "weights": {
                "local_size": 99,
                "lunch_gap": 25,
                "attendance": 15,
                "signals": 20,
                "buyer": 10,
                "delivery": 10,
            }
        },
        {"min_employees_at_site": 500, "max_employees_at_site": 100},
        {"offer": {"min_cents": 2000, "max_cents": 1000, "currency": "EUR", "cta": "x"}},
        {"surprise": 1},
    ],
)
def test_invalid_campaign_is_rejected_and_nothing_saved(change, config, tmp_path, db):
    path = tmp_path / "campaign.json"
    path.write_text(json.dumps({**config, **change}))
    with pytest.raises(CommandError):
        call_command("import_campaign", str(path))
    assert Campaign.objects.count() == 0


def test_acceptance_a13_repeat_import_is_safe(cases, research, run_command):
    expected = cases["A13"]["expected"]
    before = snapshot()
    for _ in range(cases["A13"]["input"]["imports"] - 1):
        run_command("import_sites", str(SITES))
    assert snapshot() == before
    assert Site.objects.count() == expected["site_count"]
    keys = list(Evidence.objects.values_list("site", "field", "value", "scope", "source_url"))
    assert len(keys) - len(set(keys)) == expected["evidence_duplicates"]
    assert len(keys) == 20
    run = run_campaign(research, "research")
    assert run.results.filter(qualified=True).count() == expected["qualified_count"]


def test_import_fabricates_nothing(research):
    for site in Site.objects.select_related("company"):
        assert site.site_staff is site.city_staff is site.daily_attendance is None
        assert site.company.company_staff is site.company.global_staff is None
        assert (
            site.lunch_dissatisfied is site.attendance_confirmed is site.delivery_confirmed is None
        )
        assert site.city_staff_band.startswith(">1000")
    assert dict(Site.objects.values_list("site_id", "canteen")) == {
        "datev-pa": "unknown",
        "nergie-plaerrer": "reported",
        "spk-lorenzer": "unknown",
        "nbg-ostend": "unknown",
        "vag-fuerther": "unknown",
    }
    assert not Evidence.objects.filter(field__in=["site_staff", "signal"]).exists()
    assert (
        Evidence.objects.get(site__site_id="nbg-ostend", field="city_staff_band").scope == "group"
    )


def test_public_executive_is_not_a_confirmed_buyer(research):
    assert Contact.objects.count() == 5
    assert set(Contact.objects.values_list("lunch_authority", flat=True)) == {"unconfirmed"}
    for result in run_campaign(research, "research").results.all():
        assert next(f for f in result.factors if f["factor"] == "buyer")["points"] == 0


def test_expected_review_is_never_read(campaign, tmp_path, run_command):
    def poison(rows):
        for row in rows:
            row["expected_review"] = "qualified-please"

    run_command("import_sites", rewrite_csv(tmp_path, poison))
    stored = json.dumps(snapshot(), default=str)
    assert "qualified-please" not in stored
    assert set(
        run_campaign(campaign, "research").results.values_list("eligibility", flat=True)
    ) == {"review"}


def test_changed_csv_is_reported_not_silently_applied(research, tmp_path, run_command):
    def move(rows):
        rows[0]["listed_address"] = "Neue Straße 1"

    path = rewrite_csv(tmp_path, move)
    with pytest.raises(CommandError, match="datev-pa"):
        call_command("import_sites", path)
    assert Site.objects.get(site_id="datev-pa").address == "Paumgartnerstr. 6–14"
    run_command("import_sites", path, update=True)
    assert Site.objects.get(site_id="datev-pa").address == "Neue Straße 1"
    assert Site.objects.count() == 5


def test_reviewed_canteen_survives_reimport(research, run_command):
    Site.objects.filter(site_id="datev-pa").update(canteen="no", site_staff=70)
    run_command("import_sites", str(SITES))
    site = Site.objects.get(site_id="datev-pa")
    assert (site.canteen, site.site_staff) == ("no", 70)


def test_bad_row_rolls_back_whole_file(campaign, tmp_path):
    def break_last(rows):
        rows[-1]["local_source"] = "javascript:alert(1)"

    with pytest.raises(CommandError, match="vag-fuerther"):
        call_command("import_sites", rewrite_csv(tmp_path, break_last))
    assert Site.objects.count() == Company.objects.count() == 0


def test_same_site_id_with_different_content_in_one_file_is_rejected(campaign, tmp_path):
    with pytest.raises(CommandError, match="twice"):
        call_command(
            "import_sites",
            rewrite_csv(tmp_path, lambda rows: rows + [{**rows[0], "listed_address": "Other 1"}]),
        )


def test_development_rows_match_expected_outcome(synthetic, run_command):
    expected = json.loads(DEVELOPMENT.read_text())["expected"]
    out = run_command("import_development", str(DEVELOPMENT), campaign=synthetic.version)
    assert f"{expected['duplicates']} duplicate" in out
    assert Site.objects.count() == expected["distinct_sites"]
    assert Company.objects.count() == expected["distinct_companies"]
    results = run_campaign(synthetic, "synthetic").results
    assert results.filter(size="exclude").count() == expected["below_minimum"]
    assert (
        results.filter(site__agency_listing=True, eligibility="exclude").count()
        == (expected["agency_client_ads"])
    )
    assert results.filter(size="review").count() == expected["unknown_site_staff"]
    assert (
        results.filter(size="pass", site__agency_listing=False).count()
        == (expected["size_pass_nonagency_sites"])
    )
    assert results.filter(qualified=True).count() == expected["qualified"]


def test_development_answers_are_never_read(campaign, tmp_path, run_command):
    data = json.loads(DEVELOPMENT.read_text())
    data["expected"] = {"distinct_sites": 999}
    path = tmp_path / "dev.json"
    path.write_text(json.dumps(data))
    run_command("import_development", str(path), campaign=campaign.version)
    assert Site.objects.count() == 9


def test_development_conflicting_duplicate_becomes_unknown_and_reviewed(
    campaign, tmp_path, run_command
):
    row = {"synthetic": True, "site_id": "q", "company_id": "q", "agency_listing_for_client": False}
    path = tmp_path / "dev.json"
    path.write_text(json.dumps({"rows": [{**row, "site_staff": 80}, {**row, "site_staff": 180}]}))
    run_command("import_development", str(path), campaign=campaign.version)
    assert Site.objects.get().site_staff is None
    result = run_campaign(campaign, "synthetic").results.get()
    assert (result.eligibility, result.size, result.score) == ("review", "review", 0)
    assert "disagree" in result.eligibility_reasons[0]


@pytest.mark.parametrize(
    "bad", [{"synthetic": False}, {"site_staff": "120"}, {"site_staff": -1}, {"site_staff": True}]
)
def test_development_rejects_unlabelled_or_malformed_rows(bad, campaign, tmp_path):
    row = {
        "synthetic": True,
        "site_id": "q",
        "company_id": "q",
        "site_staff": 60,
        "agency_listing_for_client": False,
        **bad,
    }
    path = tmp_path / "dev.json"
    path.write_text(json.dumps({"rows": [row]}))
    with pytest.raises(CommandError):
        call_command("import_development", str(path), campaign=campaign.version)
    assert Site.objects.count() == 0
