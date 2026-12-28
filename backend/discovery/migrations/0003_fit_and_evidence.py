from django.db import migrations, models

TABLE = "discovery_researchrank"
GUARDS = (("immutable", "UPDATE"), ("undeletable", "DELETE"))


def _create(name, action):
    return (
        f"CREATE TRIGGER {TABLE}_{name} BEFORE {action} ON {TABLE} "
        "BEGIN SELECT RAISE(ABORT, 'Run history is immutable'); END;"
    )


def _drop(name):
    return f"DROP TRIGGER IF EXISTS {TABLE}_{name};"


class Migration(migrations.Migration):
    """SQLite rebuilds the table for a new column and loses its triggers, so they are set again."""

    dependencies = [("discovery", "0002_campaign_candidates_and_research_order")]

    operations = [
        # In reverse, this comes last and restores the guards after the columns are gone.
        *(migrations.RunSQL(_drop(name), _create(name, action)) for name, action in GUARDS),
        migrations.AddField(
            "researchrank",
            "fit",
            models.TextField(blank=True, help_text="Each question about the place, answered."),
        ),
        migrations.AddField(
            "researchrank",
            "evidence_quality",
            models.TextField(blank=True, help_text="How much of the fit is known."),
        ),
        *(migrations.RunSQL(_create(name, action), _drop(name)) for name, action in GUARDS),
    ]
