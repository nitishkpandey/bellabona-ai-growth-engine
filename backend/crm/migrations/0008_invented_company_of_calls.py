from django.db import migrations

# Calls made before 29 December 2026 showed a German name on English pages.
BEFORE = "Musterwerk (simulation)"


def rename(apps, schema_editor):
    companies = apps.get_model("crm", "Company").objects
    companies.filter(data_class="synthetic", name=BEFORE).update(name="Acme Office")


class Migration(migrations.Migration):
    dependencies = [("crm", "0007_plain_campaign_names")]
    operations = [migrations.RunPython(rename, migrations.RunPython.noop)]
