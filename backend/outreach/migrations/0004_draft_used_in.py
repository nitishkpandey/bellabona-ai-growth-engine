from django.db import migrations, models


def first_use(apps, schema_editor):
    """Each draft was used by the run that wrote it. Later uses were never recorded."""
    Draft = apps.get_model("outreach", "Draft")
    through = Draft.used_in.through
    pairs = Draft.objects.values_list("pk", "result_id")
    through.objects.bulk_create(
        through(draft_id=draft, scoreresult_id=result) for draft, result in pairs
    )


class Migration(migrations.Migration):
    dependencies = [
        ("crm", "0009_company_contacts_and_closed_offices"),
        ("outreach", "0003_simulated_voice_call"),
    ]
    operations = [
        migrations.AddField(
            "draft",
            "used_in",
            models.ManyToManyField(
                editable=False,
                help_text="Every saved result whose run used this draft, the first one included.",
                related_name="used_drafts",
                to="crm.scoreresult",
            ),
        ),
        migrations.RunPython(first_use, migrations.RunPython.noop),
    ]
