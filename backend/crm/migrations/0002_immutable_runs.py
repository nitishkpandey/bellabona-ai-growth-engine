from django.db import migrations

TABLES = ("crm_campaignrun", "crm_scoreresult")


class Migration(migrations.Migration):
    """Let SQLite itself refuse updates to run history."""

    dependencies = [("crm", "0001_initial")]
    operations = [
        migrations.RunSQL(
            sql=(
                f"CREATE TRIGGER {table}_immutable BEFORE UPDATE ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'Run history is immutable'); END;"
            ),
            reverse_sql=f"DROP TRIGGER {table}_immutable;",
        )
        for table in TABLES
    ]
