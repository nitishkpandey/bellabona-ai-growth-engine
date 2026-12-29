from django.db import migrations, models


class Migration(migrations.Migration):
    """Earlier contacts keep no link, because nobody can tell afterwards who was named where."""

    dependencies = [("crm", "0009_company_contacts_and_closed_offices")]
    operations = [
        migrations.AddField(
            "contact",
            "named_in",
            models.ManyToManyField(
                editable=False,
                help_text="The evidence that names this person. It shows for which offices.",
                related_name="people",
                to="crm.evidence",
            ),
        ),
    ]
