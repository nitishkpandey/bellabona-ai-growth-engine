"""A review counts only for the text on screen, and says what the person decided."""

import pytest
from django.contrib.auth.models import AnonymousUser, Permission, User

from engines.lead_engine.verification import run_campaign
from engines.outreach_engine.approval import can_review, review_shown_text
from engines.outreach_engine.personalisation import create_email_draft
from outreach.models import Draft

pytestmark = pytest.mark.django_db


@pytest.fixture
def draft(research):
    return create_email_draft(run_campaign(research, "research").results.all()[0])[0]


@pytest.mark.parametrize(("approve", "status"), [(True, "approved"), (False, "rejected")])
def test_the_decision_is_saved_as_made(draft, admin_user, approve, status):
    draft.body = draft.body.replace("\n", "\r\n")  # What a browser sends back.
    assert review_shown_text(draft, admin_user, approve=approve)
    saved = Draft.objects.get()
    assert (saved.status, saved.reviewed_by) == (status, admin_user)


@pytest.mark.parametrize("approve", [True, False])
def test_a_changed_text_is_neither_approved_nor_rejected(draft, admin_user, approve):
    draft.body += " Changed."
    assert not review_shown_text(draft, admin_user, approve=approve)
    saved = Draft.objects.get()
    assert (saved.status, saved.reviewed_by, "Changed" in saved.body) == ("pending", None, False)


def test_only_people_with_the_permission_may_review():
    person = User.objects.create_user("reviewer")
    assert not can_review(AnonymousUser()) and not can_review(person)
    person.user_permissions.add(Permission.objects.get(codename="review_draft"))
    assert can_review(User.objects.get(pk=person.pk))
