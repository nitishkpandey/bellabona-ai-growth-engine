"""The internal task behind each request from the comparison page."""

import pytest

from engines.inbound_engine.followup import open_tasks
from engines.inbound_engine.lead_capture import save_submission
from inbound.models import FollowUpTask, Lead

pytestmark = pytest.mark.django_db


def request(key):
    details = {"name": "Test", "company": "Test GmbH", "email": "test@example.com"}
    return save_submission({"submission_key": key, "headcount": 80, "creative_id": "", **details})


def test_only_unfinished_tasks_of_the_given_requests_are_open():
    waiting, finished, _other = request("waiting"), request("finished"), request("other")
    FollowUpTask.objects.filter(lead=finished).update(status=FollowUpTask.Status.DONE)
    chosen = Lead.objects.filter(pk__in=[waiting.pk, finished.pk])
    assert [task.lead for task in open_tasks(chosen)] == [waiting]
