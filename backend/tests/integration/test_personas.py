"""Every persona a campaign can target has its own wording on every channel."""

import json

import pytest

from crm.models import CampaignRun
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine import personalisation, sequences
from engines.outreach_engine.personalisation import create_email_draft
from outreach import calls
from outreach.models import Draft

PERSONAS = [
    "Office Manager",
    "CFO",
    "HR",
    "Facility Manager",
    "Managing Director",
    "Procurement",
]


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def target(campaign, make_site, prove, run_command):
    def run(persona):
        site = make_site("s1", address="Musterweg 1", site_staff=120)
        prove(site, "listed_address", "Musterweg 1", confidence="reported")
        prove(site, "site_staff", "120")
        campaign.persona = persona
        campaign.save()
        run_campaign(campaign, "research")
        run_command("draft_sequences", folder="out")
        return list(Draft.objects.order_by("channel", "step"))

    return run


@pytest.mark.parametrize("persona", PERSONAS)
def test_every_persona_gets_a_full_sequence(target, persona):
    drafts = target(persona)
    assert [(d.channel, d.step) for d in drafts] == [
        (channel, step) for channel in ("email", "linkedin") for step in (1, 2, 3)
    ]
    assert {(d.persona, d.status) for d in drafts} == {(persona, "pending")}
    assert not any("{" in d.subject + d.body for d in drafts)
    assert all(len(d.body) <= 300 for d in drafts if d.channel == "linkedin" and d.step == 1)


@pytest.mark.parametrize("persona", PERSONAS)
def test_every_persona_has_an_email_and_a_call(target, campaign, persona):
    target(persona)
    result = CampaignRun.objects.get().results.get()
    draft, _ = create_email_draft(result)
    assert draft.persona == persona
    call = calls.create_call(campaign, "Musterwerk")
    assert calls.read_script(call).copy["personas"][persona].endswith("?")


def test_personas_do_not_share_their_wording():
    from engines.outreach_engine.sequences import COPY

    copy = json.loads(COPY.read_text(encoding="utf-8"))["personas"]
    assert set(copy) == set(PERSONAS)
    for part in ("question", "short_question", "checklist", "tip", "topic"):
        assert len({texts[part] for texts in copy.values()}) == len(PERSONAS), part


@pytest.mark.parametrize(
    ("persona", "role", "fits"),
    [
        ("HR", "Personalleiterin", True),
        ("HR", "Recruiterin", False),
        ("Facility Manager", "Leiter Gebäudemanagement", True),
        ("Managing Director", "Geschäftsführer", True),
        ("Procurement", "Leiterin Einkauf", True),
        ("Procurement", "Office Managerin", False),
    ],
)
def test_german_titles_find_their_persona(persona, role, fits):
    from discovery import shortlist
    from discovery.management.commands.rank_research import CRITERIA
    from tests.regression.test_research_shortlist import fact

    criteria = json.loads(CRITERIA.read_text(encoding="utf-8"))
    rows = [fact("s1", "contact", role, person="Erika Beispiel")]
    assert shortlist._fits_persona(rows, persona, criteria) is fits


def test_the_shipped_campaign_writes_to_hr_and_can_be_changed(db, run_command):
    from crm.models import Campaign

    run_command("import_campaign")
    campaign = Campaign.objects.get()
    assert campaign.persona == "HR"
    for path, part in (
        (personalisation.COPY, "questions"),
        (sequences.COPY, "personas"),
        (calls.COPY, "personas"),
    ):
        assert "HR" in json.loads(path.read_text(encoding="utf-8"))[part], path
    campaign.persona = "Procurement"
    campaign.save()
    assert Campaign.objects.get().persona == "Procurement"
