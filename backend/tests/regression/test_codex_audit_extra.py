"""Codex checks of 28 December: saved cities and expired leads.

The assertions are Codex's. Only the import layout follows this repository.
"""

from datetime import timedelta

import pytest
from django.utils.timezone import now

from inbound.models import Lead
from inbound.transfer import leads_as_csv, leads_as_lines
from planning import report
from tests.integration.test_launch_plan import scored  # noqa: F401

pytestmark = pytest.mark.django_db


def test_saved_city(scored, campaign):  # noqa: F811
    old = campaign.city
    assert scored([("a", {})]) == [True]
    campaign.city = "Bremen"
    campaign.save()
    assert (report.qualified_so_far(old), report.qualified_so_far("Bremen")) == (1, None)


@pytest.mark.parametrize("fmt", ["lines", "csv"])
def test_expired_export(settings, fmt):
    settings.HOSTING = {"keep_days": 14}
    lead = Lead.objects.create(
        submission_key="old", name="Test", company="Demo", email="expired@example.org", headcount=2
    )
    Lead.objects.filter(pk=lead.pk).update(created_at=now() - timedelta(days=16))
    assert lead.email not in (leads_as_lines if fmt == "lines" else leads_as_csv)()
