from django.core.exceptions import ValidationError
from django.core.management import CommandError

from crm.coverage import same_place
from crm.models import Campaign, CampaignRun, DataClass
from crm.safety import EXAMPLE
from discovery.models import Candidate


def find_campaign(version: str | None) -> Campaign:
    """Use the named campaign, or the only one there is."""
    campaigns = Campaign.objects.filter(version=version) if version else Campaign.objects.all()
    if len(campaigns) != 1:
        known = ", ".join(Campaign.objects.values_list("version", flat=True)) or "none"
        raise CommandError(f"Choose one campaign with --campaign. Available: {known}")
    return campaigns[0]


def find_run(run_id: str | None, version: str | None = None) -> CampaignRun:
    """The named run, or the newest research run for what one campaign targets today."""
    if run_id:
        try:
            run = CampaignRun.objects.filter(pk=run_id).first()
        except ValidationError as error:
            raise CommandError(f"{run_id} is not a valid run ID.") from error
        if not run:
            raise CommandError("No matching run. Use run_scoring first.")
        return run
    runs = CampaignRun.objects.filter(data_class=DataClass.RESEARCH)
    if not runs.exists():
        raise CommandError("No research run found. Use run_scoring first.")
    campaign = find_campaign(version)
    names = ("city", "region", "persona")
    for run in runs.filter(campaign=campaign):
        if all(same_place(run.settings[name], getattr(campaign, name)) for name in names):
            return run
    target = ", ".join(getattr(campaign, name) for name in names)
    raise CommandError(f"No research run found for {target}. Use run_scoring first.")


def refuse_examples() -> None:
    """Real companies are never ranked beside the invented ones of an empty first start."""
    if Candidate.objects.filter(candidate_id__startswith=EXAMPLE).exists():
        raise CommandError(
            "This database holds the invented example companies. Stop the app and rename the "
            "file backend/var/crm.sqlite3 to keep it. Then run migrate, import_campaign and "
            "this command again before the next start of ./dev."
        )
