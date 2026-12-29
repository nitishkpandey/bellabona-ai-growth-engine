import re

from django.db import migrations


def drop_number(apps, schema_editor):
    """ "nuernberg-v2" becomes "nuernberg". Saved runs never change, so they keep the old name."""
    Campaign = apps.get_model("crm", "Campaign")
    for campaign in Campaign.objects.all():
        plain = re.sub(r"-v\d+$", "", campaign.version)
        if plain != campaign.version and not Campaign.objects.filter(version=plain).exists():
            Campaign.objects.filter(pk=campaign.pk).update(version=plain)


class Migration(migrations.Migration):
    dependencies = [("crm", "0006_erased_contact")]
    operations = [migrations.RunPython(drop_number, migrations.RunPython.noop)]
