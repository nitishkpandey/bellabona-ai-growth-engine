from django.db import migrations, models


class Migration(migrations.Migration):
    """Tell imported evidence from what the page reader found, and keep inexact dates."""

    dependencies = [("crm", "0004_block_history_deletion")]
    operations = [
        migrations.AddField(
            "evidence",
            "date_as_published",
            models.CharField(
                blank=True,
                help_text="If the source gives no exact day, such as 2026-08.",
                max_length=200,
            ),
        ),
        migrations.AddField(
            "evidence",
            "origin",
            models.CharField(
                choices=[
                    ("imported", "Imported or entered by a person"),
                    ("read", "Read automatically from the page"),
                ],
                default="imported",
                editable=False,
                max_length=20,
            ),
        ),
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
                ],
                max_length=40,
            ),
        ),
    ]
