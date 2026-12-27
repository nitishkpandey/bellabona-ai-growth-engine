import pytest
from django.core.management import CommandError, call_command

from crm.models import Campaign


def test_run_scoring_explains_every_factor(research, run_command):
    out = run_command("run_scoring", explain=True)
    assert "datev-pa" in out
    assert "local_size  0/20  Staff at this site is unknown" in out
    assert out.count("/25") == 5
    assert "Qualified leads: 0" in out


def test_run_scoring_prints_the_coverage_warning(research, run_command):
    Campaign.objects.update(city="Stuttgart")
    assert "WARNING: No data source covers Stuttgart" in run_command("run_scoring")


def test_campaign_must_be_named_when_there_are_several(campaign):
    campaign.pk, campaign.version = None, "second"
    campaign.save()
    with pytest.raises(CommandError, match="nuernberg-v2, second"):
        call_command("run_scoring")


@pytest.mark.parametrize("run", ["not-an-id", "00000000-0000-0000-0000-000000000000"])
def test_export_of_an_unknown_run_fails_clearly(run, db):
    with pytest.raises(CommandError):
        call_command("export_run", run=run)


def test_run_without_results_exports_its_warning(research, run_command):
    Campaign.objects.update(city="Stuttgart")
    run_command("run_scoring")
    assert "No data source covers Stuttgart" in run_command("export_run")


@pytest.mark.parametrize("command", ["import_campaign", "import_sites", "import_development"])
def test_missing_file_is_a_clear_error(command, campaign):
    with pytest.raises(CommandError, match="nowhere"):
        call_command(command, "nowhere")
