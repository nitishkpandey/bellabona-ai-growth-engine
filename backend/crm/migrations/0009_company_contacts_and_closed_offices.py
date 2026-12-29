from django.db import migrations, models


def company_contacts(apps, schema_editor):
    """Until now a contact for the whole company was filed like one of the group above it.

    None of the research files names a contact of a group, so all of these rows mean the company.
    """
    Evidence = apps.get_model("crm", "Evidence")
    Evidence.objects.filter(field="public_contact", scope="group").update(scope="company")


class Migration(migrations.Migration):
    dependencies = [("crm", "0008_invented_company_of_calls")]
    operations = [
        migrations.AlterField(
            "evidence",
            "field",
            models.CharField(
                choices=[
                    ("site_staff", "Staff at this site"),
                    ("canteen", "Canteen at this site (yes/no)"),
                    ("lunch_dissatisfaction", "Lunch dissatisfaction (yes/no)"),
                    ("attendance", "Meaningful attendance (yes/no)"),
                    ("delivery", "Delivery feasible (yes/no)"),
                    ("signal", "Buying signal (type)"),
                    ("genuine_interest", "Genuine interest (yes/no)"),
                    ("simulated_interest", "Simulated interest (yes/no)"),
                    ("city_staff_band", "Published staff band"),
                    ("listed_address", "Published address"),
                    ("public_executive", "Public executive (role)"),
                    ("public_contact", "Published contact (role)"),
                    ("meal_note", "Lunch or canteen note"),
                    ("closed", "This office is closed (yes/no)"),
                ],
                max_length=40,
            ),
        ),
        migrations.AlterField(
            "evidence",
            "scope",
            models.CharField(
                choices=[
                    ("site", "This site"),
                    ("city", "All sites in the city"),
                    ("company", "The company"),
                    ("group", "Company or group"),
                    ("unspecified", "Not stated"),
                ],
                max_length=20,
            ),
        ),
        migrations.RunPython(company_contacts, migrations.RunPython.noop),
    ]
