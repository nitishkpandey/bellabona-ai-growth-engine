from django.db import migrations, models


class Migration(migrations.Migration):
    """Remember that a contact was erased, so no import or page reader brings it back."""

    dependencies = [("crm", "0005_evidence_origin")]
    operations = [
        migrations.CreateModel(
            "ErasedContact",
            [
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("key", models.CharField(max_length=64, unique=True)),
                ("erased_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
    ]
