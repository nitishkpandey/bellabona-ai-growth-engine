"""Changing a campaign changes the next run and leaves every earlier run alone."""

import copy

from crm.models import CampaignRun, Evidence
from engines.lead_engine.verification import run_campaign


def eligibility(run):
    return dict(run.results.values_list("site_ref", "eligibility"))


def test_threshold_change_50_to_200_keeps_the_old_run(synthetic):
    first = run_campaign(synthetic, "synthetic")
    saved = copy.deepcopy(list(first.results.order_by("pk").values()))
    synthetic.min_employees_at_site = 200
    synthetic.save()
    second = run_campaign(synthetic, "synthetic")

    assert eligibility(first) == {
        "s1": "eligible",
        "s2": "eligible",
        "s3": "eligible",
        "s4": "eligible",
        "s5": "eligible",
        "s6": "exclude",
        "s7": "exclude",
        "s8": "exclude",
        "s9": "review",
    }
    assert eligibility(second) == {
        "s1": "exclude",
        "s2": "exclude",
        "s3": "eligible",
        "s4": "eligible",
        "s5": "eligible",
        "s6": "exclude",
        "s7": "exclude",
        "s8": "exclude",
        "s9": "review",
    }
    first = CampaignRun.objects.get(pk=first.pk)
    assert first.settings["min_employees_at_site"] == 50
    assert second.settings["min_employees_at_site"] == 200
    assert first.settings_hash != second.settings_hash
    assert list(first.results.order_by("pk").values()) == saved


def test_ranking_is_repeatable(synthetic):
    runs = [run_campaign(synthetic, "synthetic") for _ in range(2)]
    orders = [list(r.results.order_by("rank").values_list("rank", "site_ref")) for r in runs]
    assert orders[0] == orders[1]
    # s8 is an excluded agency listing. Its 90 staff still earn size points, so it leads its group.
    assert [ref for _, ref in orders[0]] == ["s1", "s2", "s3", "s4", "s5", "s9", "s8", "s6", "s7"]


def test_acceptance_a12_new_city_reuses_nothing(cases, research):
    before = run_campaign(research, "research")
    case = cases["A12"]
    research.city, research.region = case["input"]["city"], case["input"]["region"]
    research.save()
    run = run_campaign(research, "research")
    assert bool(run.coverage_warning) is case["expected"]["coverage_warning"]
    assert "Stuttgart" in run.coverage_warning
    assert run.results.count() == case["expected"]["reused_nuremberg_results"]
    assert before.results.count() == 5


def test_relabelling_the_source_city_still_reuses_nothing(research):
    research.city = research.source_city = "Stuttgart"
    research.save()
    run = run_campaign(research, "research")
    assert run.coverage_warning
    assert run.results.count() == 0


def test_changed_region_warns_and_reuses_nothing(research):
    research.region = "Oberbayern"
    research.save()
    run = run_campaign(research, "research")
    assert run.coverage_warning
    assert run.results.count() == 0


def test_runs_never_mix_data_classes(research, run_command, settings):
    run_command(
        "import_development",
        str(settings.TEST_DATA_DIR / "development.json"),
        campaign=research.version,
    )
    refs = {c: set(eligibility(run_campaign(research, c))) for c in ("research", "synthetic")}
    assert len(refs["research"]) == 5
    assert len(refs["synthetic"]) == 9
    assert not refs["research"] & refs["synthetic"]
    assert run_campaign(research, "inbound_test").results.count() == 0


def test_run_records_the_evidence_it_used(research):
    before = run_campaign(research, "research").results.get(site_ref="datev-pa").evidence
    assert len(before) == 4
    assert all(item["source_url"].startswith("https://") for item in before)
    Evidence.objects.filter(site__site_id="datev-pa").delete()
    assert CampaignRun.objects.get().results.get(site_ref="datev-pa").evidence == before
