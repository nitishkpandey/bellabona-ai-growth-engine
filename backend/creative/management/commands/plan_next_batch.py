import os
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError

from creative.models import CreativeVersion
from crm.management.commands._shared import find_campaign
from crm.models import Company
from engines.creative_engine.copywriter import BriefProblem
from engines.creative_engine.export import last_run, make_batch, output_folder
from engines.creative_engine.feedback import SettingsProblem, load_settings, recommend
from engines.creative_engine.regeneration import plan_next_batch
from engines.creative_engine.report import experiment_folder, write_report
from engines.creative_engine.results import ResultProblem, load_performance, register_batch
from inbound.models import identifier


class Command(BaseCommand):
    help = "Judge the results of one source, then make and render the next ads. Nothing is sent."

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, help="Which imported results to use.")
        parser.add_argument("--output", help="Folder name for the results. Default: the source.")
        parser.add_argument("--no-model", action="store_true", help="Use only written hooks.")
        parser.add_argument(
            "--rules", dest="rules_file", type=Path, help="Another experiment settings file."
        )
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")

    def handle(self, *args, source, output, no_model, rules_file, campaign, **options):
        campaign_settings = find_campaign(campaign).as_settings()
        companies = set(Company.objects.values_list("name", flat=True))
        name = output or source
        batch = f"{name}-next"
        try:
            identifier(name)
            rules = load_settings(rules_file) if rules_file else load_settings()
            ads, simulated = load_performance(source)
            rows = recommend(ads, rules)
            plan = plan_next_batch(
                rows, source, simulated, campaign_settings, companies, rules, not no_model
            )
            target = output_folder(batch)
            wanted = {item["creative_id"] for item in plan.variants}
            lost = CreativeVersion.objects.filter(creative_id__in=set(last_run(target)) - wanted)
            if lost.exists():
                raise ResultProblem(
                    f"{batch} holds registered ads that are not in the new batch. "
                    "Choose another --output."
                )
            folder = experiment_folder(name)
            pictures, rejected = {}, []
            write_report(folder, source, simulated, rows, plan, rules, pictures)
            if plan.variants:
                result = make_batch(folder / "next_batch.json", batch, campaign_settings, companies)
                rejected = [ad for ad in result.entries if not ad["approved"]]
                register_batch(batch, campaign_settings)
                pictures = {
                    ad["creative_id"]: Path(
                        os.path.relpath(result.folder / ad["files"][0], folder.resolve())
                    ).as_posix()
                    for ad in result.entries
                    if ad["approved"]
                }
                write_report(folder, source, simulated, rows, plan, rules, pictures)
        except ValidationError as problem:
            raise CommandError(f"--output: {' '.join(problem.messages)}") from problem
        except (ResultProblem, BriefProblem, SettingsProblem) as problem:
            raise CommandError(str(problem)) from problem
        for row in rows:
            self.stdout.write(f"{row['ad'].creative_id}: {row['recommendation']}. {row['reason']}")
        for item in plan.variants:
            self.stdout.write(
                f"New {item['creative_id']}: {item['changed_variable']} "
                f"'{item['new_value']}' ({item['origin']})"
            )
        for note in plan.notes:
            self.stdout.write(f"Note: {note}")
        kind = "simulated" if simulated else "reported"
        self.stdout.write(f"Report on {kind} results: {folder / 'report.html'}")
        if rejected:
            reasons = "; ".join(f"{ad['creative_id']}: {ad['reasons'][0]}" for ad in rejected)
            raise CommandError(f"{len(rejected)} variants were rejected. {reasons}")
