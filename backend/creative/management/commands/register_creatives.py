from django.core.management import BaseCommand, CommandError

from crm.management.commands._shared import find_campaign
from engines.creative_engine.copywriter import BriefProblem
from engines.creative_engine.results import ResultProblem, register_batch


class Command(BaseCommand):
    help = "Store the finished ads of a batch, so results can be attached to exactly this content."

    def add_arguments(self, parser):
        parser.add_argument("batch", help="Folder name below var/creatives.")
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")

    def handle(self, *args, batch, campaign, **options):
        try:
            new, known = register_batch(batch, find_campaign(campaign).as_settings())
        except (ResultProblem, BriefProblem) as problem:
            raise CommandError(str(problem)) from problem
        self.stdout.write(f"{new} ads registered, {known} already known.")
