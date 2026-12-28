from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_delete


def delete_files(sender, instance, **kwargs):
    """A deleted call takes its recording and transcript with it, once the deletion is final."""
    from engines.outreach_engine.voice import delete_recording

    transaction.on_commit(lambda: delete_recording(instance))


class OutreachConfig(AppConfig):
    name = "outreach"

    def ready(self):
        post_delete.connect(delete_files, sender="outreach.VoiceCall")
