"""Independent draft integrity checks. Run under backend/tests/regression."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from crm.models import CampaignRun
from outreach.models import Draft
from tests.integration.test_sequences import draft_run, employers, private_folder  # noqa: F401

pytestmark = pytest.mark.usefixtures("private_folder")


@pytest.mark.parametrize(
    ("age", "checked", "use_signal"),
    [(0, 0, True), (61, 0, False), (1, -2, False), (10, 11, False)],
)
def test_dates(employers, draft_run, prove, age, checked, use_signal):  # noqa: F811
    site = employers(1)[0]
    today = timezone.localdate()
    prove(
        site,
        "signal",
        "office_or_hr_vacancy",
        event_date=today - timedelta(days=age),
        checked_on=today - timedelta(days=checked),
        excerpt="HR Manager (m/w/d)",
    )
    _, rows = draft_run()
    assert len(rows) == 6
    assert all(r["outbound_allowed"] == "no" for r in rows)
    assert ("Stellenausschreibung" in rows[0]["body"]) == use_signal


def test_revised_source_date_requires_new_review(employers, draft_run, prove):  # noqa: F811
    site = employers(1)[0]
    today = timezone.localdate()
    event = prove(
        site,
        "signal",
        "office_or_hr_vacancy",
        event_date=today - timedelta(days=20),
        checked_on=today,
        excerpt="HR Manager (m/w/d)",
    )
    draft_run()
    old = Draft.objects.get(channel="email", step=1)
    old.review(get_user_model().objects.create_user("test-reviewer"), approve=True)
    event.event_date = today - timedelta(days=2)
    event.save()
    _, rows = draft_run()
    first = next(r for r in rows if r["channel"] == "email" and r["step"] == "1")
    assert first["status"] == "pending"
    assert str(event.event_date) in first["evidence"]
    old.refresh_from_db()
    assert old.status == "approved"


def test_new_run_exports_current_rank(employers, draft_run, prove):  # noqa: F811
    sites = employers(2)
    draft_run()
    sites[1].attendance_confirmed = True
    sites[1].save()
    prove(sites[1], "attendance", "yes")
    _, rows = draft_run()
    latest = CampaignRun.objects.order_by("-created_at").first()
    assert latest.results.get(site=sites[1]).rank == 1
    assert rows[0]["rank"] == "1"
    assert {r["run_id"] for r in rows} == {str(latest.pk)}
