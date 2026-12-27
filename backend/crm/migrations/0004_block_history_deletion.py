from django.db import migrations, models

TABLES = ("crm_campaignrun", "crm_scoreresult")


class Migration(migrations.Migration):
    """Refuse deletion of run history, and allow "unknown" for agency listings.

    SQLite rebuilds a table when Django alters it, which drops its triggers. Any later migration
    that alters these two tables must create both triggers again. The tests check for this.
    """

    dependencies = [("crm", "0003_split_company_headcount")]
    operations = [
        migrations.AlterField(
            "site",
            "agency_listing",
            models.BooleanField(
                blank=True,
                help_text="Is this an advert by an agency for an unnamed client?",
                null=True,
            ),
        ),
        *(
            migrations.RunSQL(
                sql=(
                    f"CREATE TRIGGER {table}_undeletable BEFORE DELETE ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'Run history is immutable'); END;"
                ),
                reverse_sql=f"DROP TRIGGER {table}_undeletable;",
            )
            for table in TABLES
        ),
    ]
