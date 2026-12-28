from django.core.management import BaseCommand, CommandError

from inbound.models import Lead


class Command(BaseCommand):
    help = "Delete one lead and its task. Takes the submission key, which names nobody."

    def add_arguments(self, parser):
        parser.add_argument("submission_key")

    def handle(self, *args, submission_key, **options):
        if not Lead.objects.filter(submission_key=submission_key).delete()[0]:
            raise CommandError("No lead has this key.")
        self.stdout.write("Removed the lead and its task.")
