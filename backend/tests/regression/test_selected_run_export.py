"""A saved draft keeps its text and review; the export describes the run that was selected."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from crm.models import CampaignRun, Contact, ScoreResult
from outreach.models import Draft
from tests.integration.test_sequences import draft_run, employers, private_folder  # noqa: F401

pytestmark = pytest.mark.usefixtures("private_folder")


def test_a_later_run_updates_the_context_but_not_the_saved_drafts(
    employers,  # noqa: F811
    draft_run,  # noqa: F811
    prove,
):
    """The messages state the staff number, so it is the same in both runs here."""
    site = employers(1, agency_listing=None)[0]
    text, rows = draft_run(include_unverified=True)
    first_run = CampaignRun.objects.get()
    assert "PREVIEW" in text
    assert "Qualified leads among them: 0" in text
    assert {(r["eligibility"], r["use"], r["verified_buyer"]) for r in rows} == {
        ("review", "internal preview", "no")
    }
    edited, approved = Draft.objects.order_by("pk")[:2]
    edited.body = "Von Hand geschrieben?"
    edited.save()
    approved.review(get_user_model().objects.create_user("reviewer"), approve=True)
    before = list(Draft.objects.order_by("pk").values())
    snapshots = list(ScoreResult.objects.values())

    site.agency_listing, site.canteen = False, "no"
    site.attendance_confirmed = site.delivery_confirmed = True
    site.save()
    for name, value in [("canteen", "no"), ("attendance", "yes")]:
        prove(site, name, value)
    prove(site, "delivery", "yes")
    prove(site, "genuine_interest", "yes")
    buyer = Contact.objects.create(
        company=site.company,
        name="Erika Beispiel",
        role="Office Manager",
        persona="Office Manager",
        lunch_authority="confirmed",
        source_url="https://example.com/a",
        checked_on="2026-12-27",
    )
    text, rows = draft_run()
    result = ScoreResult.objects.exclude(run=first_run).get()
    assert result.qualified
    assert "PREVIEW" not in text
    assert "Qualified leads among them: 1" in text
    assert "New drafts: 0" in text
    assert {(r["eligibility"], r["use"], r["verified_buyer"]) for r in rows} == {
        ("eligible", "qualified lead", "yes")
    }
    assert {(r["score"], r["run_id"]) for r in rows} == {(str(result.score), str(result.run_id))}
    assert (rows[0]["body"], rows[1]["status"]) == ("Von Hand geschrieben?", "approved")
    assert list(Draft.objects.order_by("pk").values()) == before
    assert list(ScoreResult.objects.filter(run=first_run).values()) == snapshots

    # Choosing the first run again describes that run, whatever happened since.
    buyer.delete()
    text, rows = draft_run(score=False, run=str(first_run.pk), include_unverified=True)
    assert "PREVIEW" in text
    assert {(r["eligibility"], r["use"], r["run_id"]) for r in rows} == {
        ("review", "internal preview", str(first_run.pk))
    }
    # The later run was scored with a verified buyer, and the export still says so.
    _, rows = draft_run(score=False, run=str(result.run_id))
    assert {r["verified_buyer"] for r in rows} == {"yes"}


def test_reading_the_same_page_again_keeps_the_review(employers, draft_run, prove):  # noqa: F811
    today = timezone.localdate()
    row = prove(
        employers(1)[0],
        "signal",
        "office_opening_or_move",
        event_date=today - timedelta(days=9),
        checked_on=today - timedelta(days=5),
    )
    draft_run()
    draft = Draft.objects.get(channel="email", step=1)
    draft.review(get_user_model().objects.create_user("reviewer"), approve=True)
    row.checked_on = today
    row.save()
    text, rows = draft_run()
    assert "New drafts: 0" in text
    assert rows[0]["status"] == "approved"


def test_only_a_signal_date_is_part_of_the_draft_key(employers, draft_run, prove):  # noqa: F811
    site = employers(1)[0]
    draft_run()
    site.evidence.filter(field="listed_address").update(event_date=timezone.localdate())
    text, _ = draft_run()
    assert "New drafts: 0" in text


def test_a_staff_number_found_later_makes_new_drafts_and_keeps_the_old(
    employers,  # noqa: F811
    draft_run,  # noqa: F811
    prove,
):
    """Whoever approved a text did not approve a number that stands in it only now."""
    site = employers(1, staff=None)[0]
    draft_run(include_unverified=True)
    for draft in Draft.objects.all():
        draft.review(get_user_model().objects.get_or_create(username="reviewer")[0], approve=True)
    before = list(Draft.objects.order_by("pk").values())
    site.site_staff = 120
    site.save()
    prove(site, "site_staff", "120")
    text, rows = draft_run(include_unverified=True)
    assert "New drafts: 4" in text
    assert list(Draft.objects.order_by("pk").values())[:6] == before
    new = Draft.objects.exclude(pk__in=[row["id"] for row in before])
    assert {(d.channel, d.step, d.status) for d in new} == {
        ("email", 1, "pending"),
        ("email", 2, "pending"),
        ("email", 3, "pending"),
        ("linkedin", 1, "pending"),
    }
    assert all("120" in d.body for d in new)
    assert [r["status"] for r in rows].count("approved") == 2
