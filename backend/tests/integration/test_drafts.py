"""Drafts: one approved template, traceable facts, and approval that never outlives an edit."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.management import CommandError
from django.urls import reverse

from crm.models import Contact
from crm.safety import external_action
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine.personalisation import create_email_draft
from outreach.models import Draft


@pytest.fixture
def result(research):
    return run_campaign(research, "research").results.get(site_ref="datev-pa")


@pytest.fixture
def draft(result):
    return create_email_draft(result)[0]


@pytest.fixture
def reviewer(db):
    return get_user_model().objects.create_user("reviewer", password="x-long-password")


def url(draft):
    return reverse("admin:outreach_draft_change", args=[draft.pk])


def seen(draft):
    draft.refresh_from_db()
    return {"seen": draft.updated_at.isoformat()}


def test_draft_is_traceable_and_only_states_supported_facts(draft, result):
    assert (draft.result, draft.persona, draft.channel, draft.step) == (
        result,
        "Office Manager",
        "email",
        1,
    )
    assert draft.status == "pending"
    assert "Paumgartnerstr. 6–14" in draft.body
    assert "?" in draft.body
    assert draft.body.startswith("Guten Tag,")
    fact = next(f for f in draft.provenance if f["field"] == "listed_address")
    assert fact["value"] in draft.body
    assert fact["source_url"].startswith("https://www.datev.de/")
    # No link, price or other number beyond the published address.
    assert "http" not in draft.body
    assert re.findall(r"\d+", draft.body) == ["6", "14"]
    for unknown in ("Kantine", "Testkontakt", "€", "Prof."):
        assert unknown not in draft.body


def test_review_only_site_is_labelled_as_internal_preview(draft):
    assert draft.result.qualified is False
    assert draft.is_internal_preview is True


def test_named_executive_without_authority_is_never_addressed(draft):
    assert Contact.objects.filter(company=draft.result.site.company).exists()
    assert draft.has_verified_buyer is False


def test_missing_buyer_still_gives_a_neutral_draft(result):
    Contact.objects.all().delete()
    assert create_email_draft(result)[0].body.startswith("Guten Tag,")


def test_unsupported_address_is_refused(campaign, make_site):
    make_site(address="Erfundene Straße 1")
    result = run_campaign(campaign, "research").results.get()
    with pytest.raises(ValidationError, match="address"):
        create_email_draft(result)
    assert Draft.objects.count() == 0


def test_address_backed_by_different_evidence_is_refused(campaign, make_site, prove):
    prove(make_site(address="Straße 1"), "listed_address", "Straße 2")
    with pytest.raises(ValidationError, match="address"):
        create_email_draft(run_campaign(campaign, "research").results.get())


@pytest.mark.parametrize(
    ("sourced", "drafted"),
    [
        ("Straße 1, 90402 Nürnberg", True),
        ("Straße 1, 90762 Fürth", False),  # The same street in another town.
        ("Straße 11, 90402 Nürnberg", False),
        ("90402 Nürnberg", False),
        ("Straße 1, 10115", False),  # A postcode without a town could be anywhere.
    ],
)
def test_a_source_may_add_postcode_and_town_to_the_address(
    campaign, make_site, prove, sourced, drafted
):
    prove(make_site(address="Straße 1", city="Nürnberg"), "listed_address", sourced)
    result = run_campaign(campaign, "research").results.get()
    if drafted:
        assert "Straße 1 in Nürnberg" in create_email_draft(result)[0].body
    else:
        with pytest.raises(ValidationError, match="address"):
            create_email_draft(result)


def test_a_second_source_for_the_address_makes_no_second_draft(campaign, make_site, prove):
    site = make_site(address="Straße 1", city="Nürnberg")
    prove(site, "listed_address", "Straße 1, 90402 Nürnberg", source_url="https://example.com/a")
    first, _ = create_email_draft(run_campaign(campaign, "research").results.get())
    prove(site, "listed_address", "Straße 1", source_url="https://example.com/b")
    again, created = create_email_draft(run_campaign(campaign, "research").results.get())
    assert (again.pk, created) == (first.pk, False)


def test_excluded_site_and_synthetic_site_are_refused(campaign, make_site, prove, synthetic):
    prove(make_site(address="Straße 1", agency_listing=True), "listed_address", "Straße 1")
    with pytest.raises(ValidationError, match="excluded"):
        create_email_draft(run_campaign(campaign, "research").results.get())
    with pytest.raises(ValidationError, match="research"):
        create_email_draft(run_campaign(synthetic, "synthetic").results.first())


def test_unchanged_rerun_keeps_one_draft_and_the_human_edit(draft, research):
    draft.body += "\nVon Hand ergänzt."
    draft.save()
    again, created = create_email_draft(
        run_campaign(research, "research").results.get(site_ref="datev-pa")
    )
    assert (again.pk, created) == (draft.pk, False)
    assert "Von Hand ergänzt." in again.body
    assert Draft.objects.count() == 1


def test_changed_persona_gives_a_new_draft_and_leaves_the_first(draft, research):
    before = Draft.objects.filter(pk=draft.pk).values().get()
    research.persona = "CFO"
    research.save()
    second, created = create_email_draft(
        run_campaign(research, "research").results.get(site_ref="datev-pa")
    )
    assert created
    assert second.persona == "CFO"
    assert "Kosten" in second.body
    assert "Kosten" not in draft.body
    assert Draft.objects.filter(pk=draft.pk).values().get() == before


def test_persona_without_approved_copy_is_refused(research):
    research.persona = "Astronaut"
    research.save()
    with pytest.raises(ValidationError, match="Astronaut"):
        create_email_draft(run_campaign(research, "research").results.first())


def test_acceptance_a14_edit_clears_approval(draft, reviewer, cases):
    case = cases["A14"]
    draft.review(reviewer, approve=case["input"]["approved"])
    assert (draft.status, draft.reviewed_by) == ("approved", reviewer)
    assert draft.reviewed_at is not None
    draft.body += " Geändert."
    draft.status = "approved"  # A stale approval submitted together with the edit.
    draft.save()
    draft.refresh_from_db()
    assert (draft.status == "approved") is case["expected"]["approved"]
    assert (draft.reviewed_by, draft.reviewed_at) == (None, None)
    decision = external_action(approved=True, requested_mode="live")
    assert decision.external_actions == case["expected"]["external_actions"]


def test_partial_save_cannot_keep_a_stale_approval(draft, reviewer):
    draft.review(reviewer, approve=True)
    draft.body += " Geändert."
    draft.save(update_fields=["body"])
    draft.refresh_from_db()
    assert draft.status == "pending"


def test_rejection_is_recorded(draft, reviewer):
    draft.review(reviewer, approve=False)
    draft.refresh_from_db()
    assert (draft.status, draft.reviewed_by) == ("rejected", reviewer)


def test_admin_approves_exactly_the_text_on_screen(admin_client, admin_user, draft):
    shown = {"subject": draft.subject, "body": draft.body}
    page = admin_client.get(url(draft)).content.decode()
    assert 'name="_approve"' in page
    assert "Internal preview" in page
    admin_client.post(url(draft), {**shown, **seen(draft), "_approve": "1"})
    draft.refresh_from_db()
    assert (draft.status, draft.reviewed_by) == ("approved", admin_user)
    # Editing and pressing approve in one step saves the edit but needs a second look.
    admin_client.post(url(draft), {**shown, **seen(draft), "body": "Neuer Text?", "_approve": "1"})
    draft.refresh_from_db()
    assert (draft.body, draft.status, draft.reviewed_by) == ("Neuer Text?", "pending", None)


def test_admin_browser_line_endings_do_not_count_as_an_edit(admin_client, draft):
    body = draft.body.replace("\n", "\r\n")
    admin_client.post(
        url(draft), {"subject": draft.subject, "body": body, **seen(draft), "_approve": "1"}
    )
    draft.refresh_from_db()
    assert draft.status == "approved"
    admin_client.post(
        url(draft), {"subject": draft.subject, "body": body, **seen(draft), "_save": "1"}
    )
    draft.refresh_from_db()
    assert draft.status == "approved"


def test_posted_status_is_ignored(admin_client, draft):
    admin_client.post(
        url(draft),
        {
            "subject": draft.subject,
            "body": draft.body,
            **seen(draft),
            "status": "approved",
            "_save": "1",
        },
    )
    draft.refresh_from_db()
    assert draft.status == "pending"


def test_anonymous_and_plain_users_are_denied(client, draft, reviewer):
    for login in (False, True):
        if login:
            client.force_login(reviewer)
        response = client.post(url(draft), {"_approve": "1"})
        assert response.status_code == 302
        assert "/admin/login/" in response["Location"]
    draft.refresh_from_db()
    assert draft.status == "pending"


def test_editor_without_review_permission_cannot_approve(client, draft, reviewer):
    reviewer.is_staff = True
    reviewer.save()
    reviewer.user_permissions.set(
        Permission.objects.filter(codename__in=["view_draft", "change_draft"])
    )
    client.force_login(reviewer)
    assert 'name="_approve"' not in client.get(url(draft)).content.decode()
    response = client.post(
        url(draft), {"subject": draft.subject, "body": draft.body, **seen(draft), "_approve": "1"}
    )
    assert response.status_code == 403
    draft.refresh_from_db()
    assert draft.status == "pending"


def test_command_drafts_the_top_ranked_site_once(research, run_command):
    run_campaign(research, "research")
    assert "created" in run_command("draft_email")
    assert "already exists" in run_command("draft_email")
    assert Draft.objects.get().result.site_ref == "datev-pa"
    with pytest.raises(CommandError, match="nowhere"):
        run_command("draft_email", site="nowhere")
