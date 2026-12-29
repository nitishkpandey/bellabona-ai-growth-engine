"""Changing a campaign, a draft's text, a contact or a request on the dashboard."""

from io import StringIO

import pytest
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.test import Client

from crm.models import Campaign, CampaignRun, Company, Contact, ErasedContact
from inbound.models import FollowUpTask, Lead
from inbound.transfer import import_lines
from outreach.models import Draft
from tests.integration.test_operator_actions import filled  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401


def page(campaign):
    return f"/api/v1/campaigns/{campaign.pk}/"


def typed(client, campaign):
    """What the form on the page holds when nobody has changed anything."""
    answer = client.get(page(campaign)).json()
    fields = {k: "" if v is None else v for k, v in answer["campaign"].items() if k != "id"}
    return {**fields, "user": answer["user"]}


def save_settings(client, campaign, **changes):
    data = {**typed(client, campaign), **changes}
    answer = client.post(f"{page(campaign)}save/", data)
    assert answer.status_code == 200, answer.json()
    return answer.json()


def test_the_form_offers_what_can_be_chosen(filled, admin_client):  # noqa: F811
    answer = admin_client.get(page(filled)).json()
    assert answer["choices"]["cities"] == ["Bremen", "Nürnberg"]
    assert {"HR", "CFO", "Office Manager"} <= set(answer["choices"]["personas"])
    assert (answer["campaign"]["city"], answer["campaign"]["persona"]) == ("Nürnberg", "HR")
    values = [item["value"] for item in answer["choices"]["industries"]]
    assert set(answer["campaign"]["industries"]) <= set(values)
    assert answer["campaign"]["offer_min_cents"] == "7.90"
    admin_client.cookies["lang"] = "de"
    german = admin_client.get(page(filled))
    assert german.json()["campaign"]["offer_min_cents"] == "7,90"


def test_saving_changes_the_campaign_and_nothing_else(filled, admin_client):  # noqa: F811
    runs, drafts = CampaignRun.objects.count(), Draft.objects.count()
    before = Campaign.objects.values().get()
    answer = save_settings(admin_client, filled, city="Bremen", persona="CFO")
    assert answer["next"].startswith(("/dashboard/", "/admin/"))
    after = Campaign.objects.values().get()
    changed = {name for name in after if after[name] != before[name]}
    area = {"region", "source_city", "source_region", "regional_extract", "candidate_source"}
    assert changed == {"city", "persona", "updated_at"} | area  # The map belongs to the city.
    assert after["regional_extract"].endswith("/bremen.html")
    assert (after["city"], after["region"], after["source_city"]) == ("Bremen",) * 3
    assert (CampaignRun.objects.count(), Draft.objects.count()) == (runs, drafts)
    assert LogEntry.objects.get().object_id == str(filled.pk)


def test_a_mistake_is_named_and_nothing_is_saved(filled, admin_client):  # noqa: F811
    before = Campaign.objects.values().get()
    wrong = {"weight_buyer": 99, "offer_min_cents": "20"}
    answer = admin_client.post(f"{page(filled)}save/", {**typed(admin_client, filled), **wrong})
    assert answer.status_code == 400 and answer.json()["error"]
    assert "<" not in answer.json()["error"]
    assert Campaign.objects.values().get() == before


def test_an_older_page_does_not_overwrite_a_newer_campaign(filled, admin_client):  # noqa: F811
    old = typed(admin_client, filled)
    save_settings(admin_client, filled, persona="CFO")
    assert admin_client.post(f"{page(filled)}save/", {**old, "city": "Bremen"}).status_code == 409
    filled.refresh_from_db()
    assert (filled.city, filled.persona) == ("Nürnberg", "CFO")


def test_every_change_needs_its_right_and_a_token(filled, client, admin_user):  # noqa: F811
    draft, contact = Draft.objects.all()[0], Contact.objects.all()[0]
    lead = Lead.objects.create(
        submission_key="a" * 32, company="Test", name="T", email="t@example.com", headcount=5
    )
    addresses = (
        f"{page(filled)}save/",
        f"/api/v1/outreach/{draft.pk}/text/",
        f"/api/v1/contacts/{contact.pk}/erase/",
        f"/api/v1/inbound/{lead.pk}/delete/",
    )
    rights = ("view_campaign", "view_draft", "view_contact", "view_lead")
    reader = User.objects.create_user("reader", is_staff=True)
    reader.user_permissions.set(Permission.objects.filter(codename__in=rights))
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(admin_user)
    for address in addresses:
        assert Client().post(address).status_code == 401, address
        assert strict.post(address, {"user": "admin"}).status_code == 403, address
    client.force_login(reader)
    for address in addresses:
        assert client.post(address, {"user": "reader"}).status_code == 403, address
        assert client.get(address).status_code == 405, address
    for kept in (draft, contact, lead):
        kept.refresh_from_db()  # Fails if it is gone.


def test_a_changed_text_loses_its_approval(filled, admin_client):  # noqa: F811
    draft = Draft.objects.filter(channel="email")[0]
    address = f"/api/v1/outreach/{draft.pk}/"
    decide = {"decision": "approve", "user": "admin", "seen": draft.updated_at.isoformat()}
    assert admin_client.post(f"{address}review/", decide).status_code == 200
    seen = admin_client.get(address).json()["draft"]["seen"]
    text = {"subject": "Neu", "body": draft.body + "\n\nEin Satz mehr.", "user": "admin"}
    assert admin_client.post(f"{address}text/", {**text, "seen": "old"}).status_code == 409
    assert admin_client.post(f"{address}text/", {**text, "seen": seen}).status_code == 200
    draft.refresh_from_db()
    assert (draft.subject, draft.status, draft.reviewed_by) == ("Neu", "pending", None)
    assert draft.body.endswith("Ein Satz mehr.")


def test_an_erased_person_is_gone_and_leaves_only_a_fingerprint(filled, admin_client):  # noqa: F811
    company = Company.objects.get(name__contains="Celesta")
    person, colleague = company.contacts.all()
    Contact.objects.create(  # The same person again, found in another role.
        company=company,
        name=f"Dr. {person.name}",
        role="Office Manager",
        source_url=person.source_url,
        checked_on=person.checked_on,
    )
    others, before = Contact.objects.exclude(company=company).count(), ErasedContact.objects.count()
    address = f"/api/v1/contacts/{person.pk}/erase/"
    assert admin_client.post(address, {"user": "admin"}).status_code == 200
    assert list(company.contacts.all()) == [colleague]
    assert Contact.objects.exclude(company=company).count() == others
    assert ErasedContact.objects.count() == before + 1
    assert person.name not in str(list(ErasedContact.objects.values()))
    logged = LogEntry.objects.filter(action_flag=DELETION)
    assert logged.count() == 2 and person.name not in str(list(logged.values()))
    assert admin_client.post(address, {"user": "admin"}).status_code == 404


def test_only_the_chosen_request_is_deleted_and_it_is_not_collected_again(admin_client):
    chosen, other = (
        Lead.objects.create(
            submission_key=letter * 32,
            company=f"Test {letter}",
            name="T",
            email=f"{letter}@example.com",
            headcount=5,
        )
        for letter in "ab"
    )
    for lead in (chosen, other):
        FollowUpTask.objects.create(lead=lead, title="Call back")
    collected = StringIO()
    call_command("export_leads", stdout=collected)
    address = f"/api/v1/inbound/{chosen.pk}/delete/"
    assert admin_client.post(address, {"user": "admin"}).status_code == 200
    assert admin_client.post(address, {"user": "admin"}).status_code == 404
    assert Lead.objects.get() == other and FollowUpTask.objects.get().lead == other
    logged = LogEntry.objects.get(action_flag=DELETION)
    assert (logged.object_id, logged.user.username) == (str(chosen.pk), "admin")
    assert "a@example.com" not in str(vars(logged)) and "Test a" not in str(vars(logged))
    # The hosted form still has it.
    counts = import_lines(collected.getvalue().splitlines())
    assert counts == {"new": 0, "known": 1, "edited here": 0, "deleted here": 1}
    assert Lead.objects.get() == other


@pytest.mark.urls("inbound.urls")
def test_the_public_calculator_has_none_of_it(admin_client):
    for address in ("campaigns/1/", "campaigns/1/save/", "contacts/1/erase/", "inbound/1/delete/"):
        assert admin_client.post(f"/api/v1/{address}").status_code == 404
