from importlib import import_module

from django.db import migrations, models

earlier = import_module("discovery.migrations.0003_fit_and_evidence")
_create, _drop, GUARDS = earlier._create, earlier._drop, earlier.GUARDS


class Migration(migrations.Migration):
    """Earlier runs keep no reasons, because nobody can tell afterwards what they rested on."""

    dependencies = [("discovery", "0003_fit_and_evidence")]

    operations = [
        *(migrations.RunSQL(_drop(name), _create(name, action)) for name, action in GUARDS),
        migrations.AddField(
            "researchrank",
            "why",
            models.JSONField(
                blank=True, default=dict, help_text="Facts and gaps with their points."
            ),
        ),
        *(migrations.RunSQL(_create(name, action), _drop(name)) for name, action in GUARDS),
    ]
