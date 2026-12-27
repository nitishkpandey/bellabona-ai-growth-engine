from django.core.management import CommandError

from crm.models import Campaign


def find_campaign(version: str | None) -> Campaign:
    """Use the named campaign, or the only one there is."""
    campaigns = Campaign.objects.filter(version=version) if version else Campaign.objects.all()
    if len(campaigns) != 1:
        known = ", ".join(Campaign.objects.values_list("version", flat=True)) or "none"
        raise CommandError(f"Choose one campaign with --campaign. Available: {known}")
    return campaigns[0]
