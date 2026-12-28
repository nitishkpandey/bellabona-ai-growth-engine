from django.core.management import BaseCommand

from crm.models import DataClass
from engines.lead_engine.verification import run_campaign

from ._shared import find_campaign


class Command(BaseCommand):
    help = "Score sites with the saved campaign settings and keep the result as a new run."

    def add_arguments(self, parser):
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")
        parser.add_argument("--data-class", choices=DataClass.values, default=DataClass.RESEARCH)
        parser.add_argument(
            "--explain", action="store_true", help="Show the reason for each point."
        )

    def handle(self, *args, campaign, data_class, explain, **options):
        run = run_campaign(find_campaign(campaign), data_class)
        low, high = run.settings["min_employees_at_site"], run.settings["max_employees_at_site"]
        self.stdout.write(f"Run {run.pk}")
        self.stdout.write(
            f"{run.settings['city']}, {data_class}, staff {low} to {high or 'no maximum'}"
        )
        if run.coverage_warning:
            self.stdout.write(f"WARNING: {run.coverage_warning}")
        for note in run.notes:
            self.stdout.write(f"Note: {note}")
        for r in run.results.order_by("rank"):
            extra = ", low priority" if r.low_priority else ""
            self.stdout.write(
                f"{r.rank:>3}. {r.site_ref:<18} {r.score:>5}  {r.eligibility}{extra}: "
                f"{'; '.join(r.eligibility_reasons)}"
            )
            if explain:
                for f in r.factors:
                    self.stdout.write(
                        f"       {f['factor']:<11} {f['points']:g}/{f['max']}  {f['reason']}"
                    )
        self.stdout.write(f"Qualified leads: {run.results.filter(qualified=True).count()}")
