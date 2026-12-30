from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import DatabaseError
from django.utils import translation

from planning import report
from planning.economics import PlanProblem


class Command(BaseCommand):
    help = "Calculate the launch plan and write it as one page (HTML and PDF) with its audit."

    def add_arguments(self, parser):
        parser.add_argument("--target", help="Qualified companies wanted.")
        parser.add_argument("--days", help="Duration of the plan.")
        parser.add_argument("--ad-budget", help="Euros for ads, net of VAT.")
        parser.add_argument(
            "--campaign", type=Path, default=settings.CAMPAIGNS_DIR / "campaign.json"
        )
        parser.add_argument("--assumptions", type=Path, default=report.ASSUMPTIONS)
        parser.add_argument("--language", choices=("en", "de"), default="en")
        parser.add_argument(
            "--output", type=Path, help="Default: var/planning, and var/planning/de in German."
        )
        parser.add_argument("--no-pdf", action="store_true", help="Write only HTML and audit.")
        parser.add_argument("--browser", help="Path of the Chrome that prints the PDF.")

    def handle(self, *args, campaign, assumptions, output, no_pdf, browser, **options):
        language = options["language"]
        planning = settings.VAR_DIR / "planning"
        output = output or (planning / "de" if language == "de" else planning)
        given = {
            "target_qualified": options["target"],
            "duration_days": options["days"],
            "ad_budget_eur": options["ad_budget"],
        }
        try:
            values = report.read_json(assumptions)
            place = report.read_json(campaign)
            values["plan"] = {
                **values.get("plan", {}),
                **{key: value for key, value in given.items() if value is not None},
            }
            if not place.get("city"):
                raise PlanProblem("The campaign needs a city.")
            with translation.override(language):
                page, audit = report.build(values, place, self._so_far(place["city"]))
                report.write(page, audit, output.resolve(), pdf=not no_pdf, browser=browser)
        except PlanProblem as problem:
            raise CommandError(str(problem)) from problem
        base = page["base"]
        self.stdout.write(
            f"{page['city']}, {page['days']} days, target {page['target']}. "
            f"Forecast, not a result: {base.companies} qualified companies for "
            f"{report.euro(base.costs.total())}, {report.euro(base.cost_per_lead)} each. "
            f"{self._route(page)}\nSaved in {output}."
        )

    def _route(self, page: dict) -> str:
        route = page["route"]
        if "ad_budget" not in route:
            return f"No route to {page['target']} within the channels' limits."
        return (
            f"{page['target']} needs {report.euro(route['ad_spend'])} of ads "
            f"({route['split']}) and every {route['scenario']} assumption."
        )

    def _so_far(self, city: str) -> int | None:
        try:
            return report.qualified_so_far(city)
        except DatabaseError:  # A computer without the research database can still plan.
            self.stderr.write("No research database here: using the count noted in the settings.")
            return None
