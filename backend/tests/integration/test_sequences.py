"""Sequences for ten invented employers: six sourced, reviewable messages each, never sent."""

import csv
import io
import json
import re

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import CommandError
from django.urls import reverse
from django.utils import timezone

from crm.models import CampaignRun, Contact, ScoreResult
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine.personalisation import create_email_draft
from outreach.models import Draft

NAMES = [
    "Ahorn",
    "Birke",
    "Celesta",
    "Distel",
    "Efeu",
    "Fichte",
    "Ginster",
    "Hasel",
    "Iris",
    "Jasmin",
    "Kiefer",
    "Linde",
]


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def employers(make_site, prove):
    """Employers with a sourced address and, unless told otherwise, proven staff numbers."""

    def make(count, first=0, staff=120, **values):
        sites = []
        for number in range(first, first + count):
            address = f"Musterweg {number + 1}"
            site = make_site(f"s{number:02}", address=address, site_staff=staff, **values)
            site.company.name = f"{NAMES[number]} GmbH"
            site.company.save()
            prove(site, "listed_address", address, confidence="reported")
            if staff:
                prove(site, "site_staff", str(staff))
            sites.append(site)
        return sites

    return make


@pytest.fixture
def draft_run(campaign, run_command, tmp_path):
    """Score, draft and read the export back."""
    used = iter(range(100))

    def call(score=True, **options):
        if score:
            run_campaign(campaign, "research")
        folder = f"out-{next(used)}"
        text = run_command("draft_sequences", folder=folder, **options)
        data = (tmp_path / folder / "sequences.csv").read_text(encoding="utf-8-sig")
        return text, list(csv.DictReader(io.StringIO(data)))

    return call


def bodies():
    return "\n".join(Draft.objects.values_list("body", flat=True))


def test_ten_employers_give_sixty_unique_drafts(employers, draft_run):
    employers(12)
    text, rows = draft_run()
    drafts = Draft.objects.all()
    assert len(rows) == drafts.count() == 60
    assert len({d.body for d in drafts}) == len({d.input_key for d in drafts}) == 60
    assert [r["company"] for r in rows[::6]] == [f"{n} GmbH" for n in NAMES[:10]]
    for company in {d.result.company_name for d in drafts}:
        steps = drafts.filter(result__company_name=company).values_list("channel", "step")
        assert set(steps) == {(c, s) for c in ("email", "linkedin") for s in (1, 2, 3)}
    assert "Employers with a full sequence: 10 of 10" in text
    assert "No AI model" in text


def test_every_message_is_neutral_sourced_timed_and_asks_one_thing(employers, draft_run):
    employers(2)
    draft_run()
    for draft in Draft.objects.all():
        assert draft.body.startswith("Guten Tag")
        assert draft.body.count("?") == 1
        assert draft.timing.startswith("Tag ")
        assert bool(draft.subject) is (draft.channel == "email")
        assert draft.status == "pending"
        assert "{" not in draft.body + draft.subject
        for word in ("Kantine", "€", "Euro", "Prozent", "http"):
            assert word not in draft.body
        fact = draft.provenance[0]
        assert (fact["field"], fact["source_url"]) == ("listed_address", "https://example.com/a")
        # The only numbers are those of the facts listed with it, and a quarter of the staff.
        stated = {f["field"]: f["value"] for f in draft.provenance if "source_url" in f}
        numbers = set(re.findall(r"\d+", " ".join(stated.values())))
        if "site_staff" in stated:
            assert stated["site_staff"] == "120" and "120" in draft.body
            numbers.add("30")
        assert set(re.findall(r"\d+", draft.body)) <= numbers


def test_a_verified_signal_opens_the_first_message(employers, draft_run, prove):
    first, second = employers(2)
    link = "https://example.com/jobs"
    today = timezone.localdate()
    dates = {"event_date": today, "checked_on": today}
    prove(first, "signal", "office_or_hr_vacancy", scope="city", source_url=link, **dates)
    prove(second, "signal", "office_or_hr_vacancy", confidence="reported", source_url=link, **dates)
    draft_run()
    openings = Draft.objects.filter(step=1)
    for draft in openings.filter(result__site=first):
        assert "Stellenausschreibung" in draft.body
        assert "Musterweg" not in draft.body
        assert draft.provenance[0]["source_url"] == link
    for draft in openings.filter(result__site=second):
        assert "Stellenausschreibung" not in draft.body
        assert link not in json.dumps(draft.provenance)


def test_unproven_claims_never_reach_the_text(employers, draft_run, prove):
    site = employers(1)[0]
    prove(site, "meal_note", "Kantine mit 300 Plätzen", confidence="reported")
    prove(site, "signal", "office_opening_or_move", scope="group")
    Contact.objects.create(
        company=site.company,
        name="Erika Beispiel",
        role="Vorstand",
        source_url="https://example.com/a",
        checked_on="2026-12-27",
    )
    _, rows = draft_run()
    assert not re.search("Kantine|300|Eröffnung|Büroeröffnung|Beispiel|Vorstand", bodies())
    assert {r["verified_buyer"] for r in rows} == {"no"}
    assert "Beispiel" not in json.dumps(rows)


def test_fewer_than_ten_shows_the_shortfall_and_never_fills_up(employers, draft_run):
    employers(3)
    employers(2, first=3, staff=None)
    text, rows = draft_run()
    assert len(rows) == 18
    assert "Employers with a full sequence: 3 of 10" in text
    assert "Shortfall: 7" in text
    assert "Left out, still unverified: 2" in text


def test_unverified_records_need_the_preview_option(employers, draft_run):
    employers(2, staff=None)
    text, rows = draft_run()
    assert rows == []
    assert "Shortfall: 10" in text
    text, rows = draft_run(include_unverified=True)
    assert len(rows) == 12
    assert {r["use"] for r in rows} == {"internal preview"}
    assert "PREVIEW" in text


def test_an_unverified_employer_is_only_drafted_as_a_preview(employers, draft_run):
    """The one database holds real research, so every such draft must carry its label."""
    employers(1, staff=None)
    draft_run()
    assert Draft.objects.count() == 0
    draft_run(include_unverified=True)
    assert Draft.objects.exists()
    assert all(draft.is_internal_preview for draft in Draft.objects.all())


def test_second_site_and_second_record_of_a_company_are_left_out(employers, draft_run):
    sites = employers(4)
    sites[1].company = sites[0].company
    sites[1].save()
    sites[2].company.name = "AHORN"  # The same firm, recorded again without its legal form.
    sites[2].company.save()
    text, rows = draft_run()
    assert [r["company"] for r in rows[::6]] == ["Ahorn GmbH", "Distel GmbH"]
    assert "Left out, same employer: 2" in text


def test_excluded_and_unsourced_companies_are_replaced_by_the_next(employers, draft_run):
    sites = employers(4)
    sites[0].agency_listing = True
    sites[0].save()
    sites[1].evidence.filter(field="listed_address").delete()
    text, rows = draft_run(limit=2)
    assert [r["company"] for r in rows[::6]] == ["Celesta GmbH", "Distel GmbH"]
    assert "s01: the address has no matching source" in text


def test_excluded_companies_are_never_used_to_fill_a_shortfall(employers, draft_run):
    employers(1)
    employers(1, first=1, agency_listing=True)
    text, rows = draft_run(include_unverified=True)
    assert {r["company"] for r in rows} == {"Ahorn GmbH"}
    assert "Left out, excluded: 1" in text
    assert "the address" not in text


def test_unknown_city_gives_no_draft(employers, draft_run):
    employers(1, city="")
    text, rows = draft_run()
    assert rows == []
    assert "s00: the city is unknown" in text


def test_one_failing_message_leaves_no_partial_sequence(employers, draft_run):
    site = employers(1)[0]
    site.company.name = "X" * 160  # Fits the first subject line, but not the second.
    site.company.save()
    text, rows = draft_run()
    assert rows == []
    assert Draft.objects.count() == 0
    assert "s00" in text


def test_synthetic_runs_are_refused(synthetic, run_command):
    run = run_campaign(synthetic, "synthetic")
    with pytest.raises(CommandError, match="research"):
        run_command("draft_sequences", folder="x", run=str(run.pk))
    with pytest.raises(CommandError, match="No research run"):
        run_command("draft_sequences", folder="x")
    assert Draft.objects.count() == 0


@pytest.mark.parametrize("options", [{"run": "nonsense"}, {"limit": 0}, {"folder": "../x"}])
def test_bad_options_are_refused(employers, draft_run, run_command, options):
    employers(1)
    draft_run()
    with pytest.raises(CommandError):
        run_command("draft_sequences", **{"folder": "y", **options})


def test_a_saved_run_can_be_chosen_and_a_folder_is_never_reused(
    employers, draft_run, run_command, campaign
):
    employers(1)
    old = run_campaign(campaign, "research")
    employers(1, first=1)
    _, rows = draft_run(run=str(old.pk))
    assert {r["company"] for r in rows} == {"Ahorn GmbH"}
    with pytest.raises(CommandError, match="folder"):
        run_command("draft_sequences", folder="out-0")


def test_rerun_keeps_edits_decisions_and_history(employers, draft_run):
    employers(2)
    draft_run()
    user = get_user_model().objects.create_user("reviewer")
    edited, approved, rejected = Draft.objects.order_by("pk")[:3]
    edited.body = "Von Hand geschrieben?"
    edited.save()
    approved.review(user, approve=True)
    rejected.review(user, approve=False)
    before = list(Draft.objects.order_by("pk").values())
    history = [list(m.objects.order_by("pk").values()) for m in (CampaignRun, ScoreResult)]
    text, rows = draft_run()
    assert list(Draft.objects.order_by("pk").values()) == before
    assert "New drafts: 0" in text
    counts = [r["status"] for r in rows]
    assert (counts.count("approved"), counts.count("rejected")) == (1, 1)
    assert "Von Hand geschrieben?" in {r["body"] for r in rows}
    for model, saved in zip((CampaignRun, ScoreResult), history, strict=True):
        kept = model.objects.filter(pk__in=[row[model._meta.pk.attname] for row in saved])
        assert list(kept.order_by("pk").values()) == saved


def test_braces_in_a_name_stay_plain_text(employers, draft_run):
    site = employers(1)[0]
    site.company.name = "{persona} {0.__class__} GmbH"
    site.company.save()
    draft_run()
    assert all(site.company.name in body for body in Draft.objects.values_list("body", flat=True))


def test_new_persona_gives_new_drafts_and_keeps_the_old(employers, draft_run, campaign):
    employers(1)
    draft_run()
    before = list(Draft.objects.order_by("pk").values())
    old = set(Draft.objects.values_list("body", flat=True))
    campaign.persona = "CFO"
    campaign.save()
    draft_run()
    assert list(Draft.objects.exclude(persona="CFO").order_by("pk").values()) == before
    new = set(Draft.objects.filter(persona="CFO").values_list("body", flat=True))
    assert len(new) == 6
    assert not new & old
    assert any("Kosten" in body for body in new)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("persona", "Astronaut", "Astronaut"),
        ("locale", "fr-FR", "fr-FR"),
        ("later_settings", {}, "outreach"),
        ("later_settings", {"outreach": {"steps_per_channel": 4, "channels": ["email"]}}, "4"),
        ("later_settings", {"outreach": {"steps_per_channel": 1, "channels": ["fax"]}}, "fax"),
    ],
)
def test_settings_without_copy_are_refused(employers, draft_run, campaign, field, value, message):
    employers(1)
    setattr(campaign, field, value)
    campaign.save()
    with pytest.raises(CommandError, match=message):
        draft_run()
    assert Draft.objects.count() == 0


def test_step_count_and_channels_follow_the_campaign(employers, draft_run, campaign):
    employers(1)
    campaign.later_settings["outreach"].update(steps_per_channel=2, channels=["linkedin"])
    campaign.save()
    _, rows = draft_run()
    assert [(r["channel"], r["step"]) for r in rows] == [("linkedin", "1"), ("linkedin", "2")]


def test_export_is_formula_safe_private_and_links_the_evidence(employers, draft_run, tmp_path):
    site = employers(1)[0]
    site.company.name = '=HYPERLINK("x")'
    site.company.save()
    _, rows = draft_run()
    assert {r["company"] for r in rows} == {'\'=HYPERLINK("x")'}
    assert not any("'" in r["body"].replace(r["company"], "") for r in rows)
    address = "listed_address: Musterweg 1 (reported, checked 2026-12-27)"
    staff = "site_staff: 120 (verified, checked 2026-12-27)"
    assert [r["evidence"] for r in rows[:3]] == [f"{address} | {staff}"] * 3
    assert rows[0]["evidence_links"] == "https://example.com/a | https://example.com/a"
    assert {(r["status"], r["outbound_allowed"]) for r in rows} == {("pending", "no")}
    file = next(tmp_path.glob("*/sequences.csv"))
    assert (file.stat().st_mode & 0o777, file.parent.stat().st_mode & 0o777) == (0o600, 0o700)


def test_linkedin_draft_is_reviewed_in_the_admin(employers, draft_run, client, admin_client):
    employers(1)
    draft_run()
    draft = Draft.objects.get(channel="linkedin", step=2)
    url = reverse("admin:outreach_draft_change", args=[draft.pk])
    form = {"subject": "", "body": draft.body, "seen": draft.updated_at.isoformat()}
    page = admin_client.get(url).content.decode()
    days = draft.timing.removeprefix("Tag ").split(",")[0]
    assert f"Day {days}, only without a reply" in page  # The CRM is in English here.
    assert "reported, checked 2026-12-27" in page
    response = admin_client.post(url, {**form, "_approve": "1"}, follow=True)
    assert "Nothing was sent" in response.content.decode()
    draft.refresh_from_db()
    assert draft.status == "approved"
    form["seen"] = draft.updated_at.isoformat()
    admin_client.post(url, {**form, "body": "Geändert?", "_save": "1"})
    draft.refresh_from_db()
    assert (draft.status, draft.reviewed_by) == ("pending", None)

    editor = get_user_model().objects.create_user("editor", is_staff=True)
    editor.user_permissions.set(
        Permission.objects.filter(codename__in=["view_draft", "change_draft"])
    )
    client.force_login(editor)
    form["seen"] = draft.updated_at.isoformat()
    assert client.post(url, {**form, "_reject": "1"}).status_code == 403
    draft.refresh_from_db()
    assert draft.status == "pending"


def test_an_email_still_needs_a_subject(employers, draft_run, admin_client):
    employers(1)
    draft_run()
    draft = Draft.objects.get(channel="email", step=1)
    url = reverse("admin:outreach_draft_change", args=[draft.pk])
    form = {"subject": "", "body": draft.body, "seen": draft.updated_at.isoformat()}
    assert admin_client.post(url, {**form, "_save": "1"}).status_code == 200
    draft.refresh_from_db()
    assert draft.subject


def test_the_single_draft_command_is_unchanged(employers, draft_run):
    employers(1)
    draft_run()
    draft, created = create_email_draft(ScoreResult.objects.first())
    assert created
    assert draft.template_version == "email-de-1"
    assert Draft.objects.count() == 7
