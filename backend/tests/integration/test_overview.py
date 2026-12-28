"""The admin start page: one view of all engines, limited to what the person may open."""

import pytest
from django.contrib.auth.models import Permission, User
from django.urls import reverse

from discovery.models import ResearchRank
from tests.integration.test_research_order import (  # noqa: F401
    employers,
    private_folder,
    researched,
    save,
)
from tests.regression.test_research_shortlist import places  # noqa: F401

START = "/admin/"


def test_the_start_page_shows_the_order_with_fit_and_evidence(
    admin_client, campaign, employers, save  # noqa: F811
):  # fmt: skip
    first, _ = employers(2)
    save(researched(first, "high"))
    page = admin_client.get(START).content.decode()
    rank = ResearchRank.objects.get(rank=1)
    assert rank.result.company_name in page
    assert "size: yes" in page and "lunch need: unknown" in page
    assert "headcount high" in page
    assert "<b>0</b> qualified leads" in page
    assert "Needs review" in page and "Open follow-ups" in page
    contact = rank.result.site.company.contacts.first()
    assert contact is None or contact.name not in page
    assert reverse("admin:crm_company_changelist") in page  # The usual tables are still there.


def test_a_changed_persona_does_not_inherit_the_old_order(
    admin_client, campaign, employers, save  # noqa: F811
):  # fmt: skip
    (only,) = employers(1)
    save(researched(only))
    campaign.persona = "Procurement"
    campaign.save()
    assert "No research for this city and persona yet" in admin_client.get(START).content.decode()


@pytest.mark.django_db
def test_nobody_sees_more_than_their_tables(client, campaign):  # noqa: F811
    person = User.objects.create_user("clerk", is_staff=True)
    client.force_login(person)
    page = client.get(START).content.decode()
    assert campaign.version not in page and "Test requests" not in page
    person.user_permissions.add(Permission.objects.get(codename="view_lead"))
    page = client.get(START).content.decode()
    assert "Test requests" in page and "Needs review" not in page
    client.logout()
    assert client.get(START).status_code == 302
