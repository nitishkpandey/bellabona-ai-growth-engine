from django.db import migrations, models


class Migration(migrations.Migration):
    """Keep the legal entity's headcount apart from the worldwide group's."""

    dependencies = [("crm", "0002_immutable_runs")]
    operations = [
        migrations.RenameField("company", "world_staff", "global_staff"),
        migrations.AlterField(
            "company",
            "global_staff",
            models.PositiveIntegerField(
                blank=True,
                help_text="Whole group worldwide. Never used as site headcount.",
                null=True,
            ),
        ),
        migrations.AddField(
            "company",
            "company_staff",
            models.PositiveIntegerField(
                blank=True,
                help_text="This legal entity, all sites. Never used as site headcount.",
                null=True,
            ),
        ),
    ]
