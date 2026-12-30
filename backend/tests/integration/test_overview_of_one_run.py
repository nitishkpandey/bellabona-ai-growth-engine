"""The overview shows one run: its drafts, its order and its reasons. All employers are invented."""

import json

import pytest
from django.core.exceptions import ValidationError
from django.core.management import CommandError
from django.urls import reverse
from django.utils import timezone

from crm.models import Campaign, CampaignRun, Contact
from discovery.models import ResearchRank
from engines.lead_engine.research import save_research
from engines.lead_engine.verification import run_campaign
from outreach.management.commands import run_city
from outreach.models import Draft
from tests.integration.test_campaign_api import ask, counts, shown
from tests.integration.test_discovery import extract  # noqa: F401
from tests.integration.test_operator_actions import filled, refresh, save_campaign  # noqa: F401
from tests.integration.test_research_order import (  # noqa: F401
    employers,
    private_folder,
    researched,
    save,
)
from tests.integration.test_run_city import city  # noqa: F401
from tests.integration.test_saved_order import TODAY, rerank
from tests.integration.test_voice_page import speech_tools  # noqa: F401
from tests.regression.test_research_shortlist import VACANCY, fact, places  # noqa: F401


def test_a_run_without_ready_employers_shows_no_drafts_of_other_runs(filled, admin_client):  # noqa: F811
    assert ask(admin_client)["drafts"] == 18
    save_campaign(admin_client, filled, min_employees_at_site=5000)
    refresh(admin_client, filled)
    answer = ask(admin_client)
    assert (answer["ready"], answer["drafts"]) == (0, 0)
    assert Draft.objects.count() == 18  # They stay on file with the run that wrote them.
    assert counts(answer) == shown(admin_client)
    assert drafts_behind_the_link(admin_client) == 0


def drafts_behind_the_link(client):
    """The older start page, which stays without a built dashboard, has a link of its own."""
    query = client.get("/admin/").context["overview"]["campaigns"][0]["drafts_query"]
    page = client.get(f"{reverse('admin:outreach_draft_changelist')}?{query}")
    return page.context["cl"].result_count


def test_drafts_that_a_later_run_uses_again_are_counted_once(filled, admin_client):  # noqa: F811
    refresh(admin_client, filled)
    answer = ask(admin_client)
    assert (answer["drafts"], Draft.objects.count()) == (18, 18)
    assert answer["links"]["drafts"].endswith(f"?run={answer['run_id']}")
    assert drafts_behind_the_link(admin_client) == 18
    assert counts(answer) == shown(admin_client)


def test_the_drafts_belong_to_the_same_run_as_the_order(filled, admin_client):  # noqa: F811
    ranked = CampaignRun.objects.get()
    run_campaign(filled, "research")  # Scored only. The order still comes from the first run.
    answer = ask(admin_client)
    assert (answer["ready"], answer["drafts"]) == (3, 18)
    assert answer["links"]["drafts"].endswith(f"?run={ranked.pk}")


def test_the_overview_gives_the_reasons_of_the_run(employers, save, admin_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(timezone, "localdate", lambda *_: TODAY)
    first, last = employers(2)
    rows = [f for s in (first, last) for f in researched(s, role="Personalleiterin")]
    save([*rows, fact(first, "attendance", "yes")])
    run = rerank(persona="HR")
    top = ask(admin_client)["employers"]
    assert [(e["rank"], e["points"], e["tied"]) for e in top] == [(1, 49, 1), (2, 34, 1)]
    assert "on-site work is documented" in [f["text"] for f in top[0]["facts"]]
    assert top[0]["gap"] and "no current buying signal" in [top[0]["gap"], *top[0]["also"]]
    assert top == [
        {**e, **w}
        for e, w in zip(
            top, admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"], strict=True
        )
    ]


def test_a_current_signal_is_always_among_the_reasons(employers, save, admin_client, monkeypatch):  # noqa: F811
    """It earns half of its 20 points, less than size, lunch gap and office days."""
    monkeypatch.setattr(timezone, "localdate", lambda *_: TODAY)
    (site,) = employers(1)
    rows = [
        fact(site, "attendance", "yes"),
        fact(site, "canteen", "no"),
        fact(site, "signal", VACANCY, event_date="2026-12-01"),
    ]
    save([*researched(site, role="Personalleiterin"), *rows])
    run = rerank(persona="HR")
    saved = [f["factor"] for f in ResearchRank.objects.get(run=run).why["facts"]]
    assert saved.index("signals") >= 2
    for page in (
        ask(admin_client)["employers"],
        admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"],
    ):
        texts = [f["text"] for f in page[0]["facts"]]
        assert len(texts) == 3 and "current signal" in texts[-1]


def change_during(monkeypatch, **values):
    """Somebody else saves other settings while the websites are being read."""
    audit = run_city.audit_sample

    def slow(*args, **options):
        Campaign.objects.update(**values)
        return audit(*args, **options)

    monkeypatch.setattr(run_city, "audit_sample", slow)


@pytest.mark.parametrize(
    "change", [{"persona": "CFO"}, {"city": "Bremen"}, {"min_employees_at_site": 200}]
)
def test_a_campaign_changed_while_a_city_is_read_saves_no_mixed_run(city, monkeypatch, change):  # noqa: F811
    change_during(monkeypatch, **change)
    with pytest.raises(CommandError, match="was changed"):
        city()
    assert not CampaignRun.objects.exists() and not Draft.objects.exists()
    assert Campaign.objects.values(*change).get() == change  # The other person's settings stay.


@pytest.mark.parametrize(
    "change", [{"persona": "CFO"}, {"city": "Hamburg"}, {"region": "Somewhere"}]
)
def test_a_move_to_another_city_does_not_hide_another_change(city, monkeypatch, change):  # noqa: F811
    Campaign.objects.update(city="Bremen", source_city="Bremen")
    change_during(monkeypatch, **change)
    with pytest.raises(CommandError, match="was changed"):
        city(city="Nuremberg")
    expected = {"city": "Bremen"} | change
    assert Campaign.objects.values(*expected).get() == expected
    assert not CampaignRun.objects.exists()


def test_unsaved_settings_are_not_ranked(campaign):
    campaign.persona = "CFO"
    with pytest.raises(ValidationError, match="was changed"):
        save_research(campaign, {}, [], TODAY)


def test_the_reasons_name_roles_and_no_people(filled, admin_client):  # noqa: F811
    text = json.dumps(ask(admin_client)["employers"])
    assert not [c.name for c in Contact.objects.all() if c.name in text]
