import django.db.models.deletion
from django.db import migrations, models

TABLE = "discovery_researchrank"


def name_the_owner(apps, schema_editor):
    """Every candidate so far belongs to the campaign and city of its discovery run."""
    Candidate = apps.get_model("discovery", "Candidate")
    for run in apps.get_model("discovery", "DiscoveryRun").objects.all():
        Candidate.objects.filter(run=run).update(campaign=run.campaign_id, search_city=run.city)


def name_the_reader(apps, schema_editor):
    """Unverified rows from pages the reader is known to have opened are its own findings.

    Everything else stays "imported", which only means that the reader never replaces it. So does
    a row that somebody added or edited in the admin, as its log shows.
    """
    touched = [
        int(pk)
        for pk in apps.get_model("admin", "LogEntry")
        .objects.filter(content_type__app_label="crm", content_type__model="evidence")
        .values_list("object_id", flat=True)
    ]
    Evidence = apps.get_model("crm", "Evidence")
    for item in apps.get_model("discovery", "Candidate").objects.exclude(audit={}):
        Evidence.objects.filter(
            site__data_class="research",
            site__site_id=item.candidate_id,
            source_url__in=list((item.audit.get("pages") or {}).values()),
            confidence="reported",
        ).exclude(pk__in=touched).update(origin="read")


def refuse_shared_candidates(apps, schema_editor):
    """Going back: before this migration a place could belong to only one campaign."""
    places = apps.get_model("discovery", "Candidate").objects.values_list("candidate_id", flat=True)
    if shared := sorted({name for name in places if list(places).count(name) > 1})[:5]:
        raise RuntimeError(
            f"Several campaigns use the same places ({', '.join(shared)} ...), which the older "
            "version cannot store. Go back with a backup of the database from before instead."
        )


class Migration(migrations.Migration):
    """Keep candidates per campaign and city, and add the unchangeable research order.

    SQLite rebuilds a table when Django alters it, which drops its triggers. Any later migration
    that alters the research order must create both triggers again.
    """

    dependencies = [
        ("crm", "0005_evidence_origin"),
        ("discovery", "0001_initial"),
        ("admin", "0003_logentry_add_action_flag_choices"),
    ]
    operations = [
        migrations.AddField(
            "candidate",
            "campaign",
            models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="candidates",
                to="crm.campaign",
            ),
        ),
        migrations.AddField(
            "candidate",
            "search_city",
            models.CharField(default="", max_length=120),
            preserve_default=False,
        ),
        migrations.RunPython(name_the_owner, migrations.RunPython.noop),
        migrations.RunPython(name_the_reader, migrations.RunPython.noop),
        migrations.AlterField(
            "candidate",
            "campaign",
            models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="candidates",
                to="crm.campaign",
            ),
        ),
        migrations.AlterField("candidate", "candidate_id", models.SlugField(max_length=60)),
        migrations.RunPython(migrations.RunPython.noop, refuse_shared_candidates),
        migrations.AddConstraint(
            "candidate",
            models.UniqueConstraint(
                fields=("campaign", "search_city", "candidate_id"), name="unique_candidate"
            ),
        ),
        migrations.CreateModel(
            "ResearchRank",
            [
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("rank", models.PositiveIntegerField()),
                ("group", models.CharField(max_length=20)),
                ("points", models.DecimalField(decimal_places=2, max_digits=5)),
                ("points_by_part", models.TextField(blank=True)),
                (
                    "tied",
                    models.PositiveIntegerField(
                        help_text="Companies with the same estimate, this included."
                    ),
                ),
                ("contact_kind", models.CharField(max_length=40)),
                (
                    "persona_contact",
                    models.BooleanField(help_text="A named contact fits the run's persona."),
                ),
                ("reasons", models.TextField(blank=True)),
                ("missing", models.TextField(blank=True)),
                (
                    "as_of",
                    models.DateField(help_text="Day that decided whether a fact was current."),
                ),
                (
                    "result",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="research_rank",
                        to="crm.scoreresult",
                    ),
                ),
                (
                    "run",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="research_ranks",
                        to="crm.campaignrun",
                    ),
                ),
            ],
            options={"ordering": ["run", "rank"], "abstract": False},
        ),
        migrations.AddConstraint(
            "researchrank",
            models.UniqueConstraint(fields=("run", "rank"), name="unique_research_rank_per_run"),
        ),
        *(
            migrations.RunSQL(
                sql=(
                    f"CREATE TRIGGER {TABLE}_{name} BEFORE {action} ON {TABLE} "
                    "BEGIN SELECT RAISE(ABORT, 'Run history is immutable'); END;"
                ),
                reverse_sql=f"DROP TRIGGER {TABLE}_{name};",
            )
            for name, action in (("immutable", "UPDATE"), ("undeletable", "DELETE"))
        ),
    ]
