"""The estimated research order, from sourced facts to internal previews. All names are invented."""

import csv
import io
import json
from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.core.management import CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from crm.models import Campaign, CampaignRun, Contact, ErasedContact, Evidence, ScoreResult, Site
from discovery.models import Candidate, DiscoveryRun, ResearchRank
from engines.lead_engine.discovery import discover, promote_sample
from engines.lead_engine.enrichment import audit_sample
from engines.lead_engine.verification import run_campaign
from outreach.models import Draft
from tests.integration.test_audit import FakeWeb
from tests.integration.test_discovery import extract, office  # noqa: F401
from tests.regression.test_research_shortlist import MOVE, complete, fact, places  # noqa: F401

NAMES = ["Ahorn", "Birke", "Celesta", "Distel", "Erle", "Fichte", "Ginster", "Hasel"]


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def employers(places):  # noqa: F811
    """Candidates osm-n1, osm-n2 ... Later ones come later in the alphabet."""

    def make(count, **values):
        for number in range(1, count + 1):
            item = places(f"osm-n{number}", address=f"Testweg {number}", **values)
            item.name = f"{NAMES[number - 1]} GmbH"
            item.save()
        return [f"osm-n{number}" for number in range(1, count + 1)]

    return make


def researched(site, points="low", role="Office Manager", **values):
    """Ready for research. A dated headcount earns 20 points, an undated one 14."""
    rows = complete(site, role=role)
    rows[1]["value"] = f"Testweg {site.removeprefix('osm-n')}"
    if points == "high":
        rows[0]["event_date"] = "2026-04-01"
    return [row | values for row in rows]


@pytest.fixture
def save(run_command, tmp_path):
    used = iter(range(99))

    def call(facts, **options):
        path = tmp_path / "facts.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            fields = [*facts[0], "reported_on", "person"] if facts else ["site_id"]
            writer = csv.DictWriter(handle, fieldnames=list(dict.fromkeys(fields)))
            writer.writeheader()
            writer.writerows(facts)
        options = {"as_of": date(2026, 12, 27), "save": True, **options}
        text = run_command("rank_research", str(path), folder=f"r{next(used)}", **options)
        return text, CampaignRun.objects.first()

    return call


@pytest.fixture
def preview(run_command, tmp_path):
    used = iter(range(99))

    def call(**options):
        folder = f"out{next(used)}"
        options = {"include_unverified": True, **options}
        text = run_command("draft_sequences", folder=folder, **options)
        data = (tmp_path / folder / "sequences.csv").read_text(encoding="utf-8-sig")
        return text, list(csv.DictReader(io.StringIO(data)))

    return call


def chosen(rows):
    return list(dict.fromkeys(r["site_id"] for r in rows))


# --- ranking reaches the CRM and the previews ----------------------------------------------


def test_the_research_order_reaches_the_crm_and_stays_an_estimate(employers, save):
    first, last = employers(2)
    text, run = save([*researched(first), *researched(last, "high")])
    ranks = [(r.result.site_ref, r.rank, float(r.points)) for r in run.research_ranks.all()]
    assert ranks == [(last, 1, 40), (first, 2, 34)]
    assert "estimated" in text and "not verified" in text
    # The official result is untouched by the estimate.
    results = ScoreResult.objects.filter(run=run)
    assert {(float(r.score), r.eligibility, r.qualified) for r in results} == {(0, "review", False)}


def test_previews_follow_the_saved_order_and_say_so(employers, save, preview):
    first, second, last = employers(3)
    save([*researched(first), *researched(second), *researched(last, "high")])
    text, rows = preview(limit=1)
    assert chosen(rows) == [last]
    assert {(r["research_rank"], r["research_points"]) for r in rows} == {("1", "40.00")}
    assert {r["selected_by"] for r in rows} == {"estimated research order, not verified"}
    assert {(r["use"], r["outbound_allowed"]) for r in rows} == {("internal preview", "no")}
    assert "PREVIEW" in text and "estimated research order" in text
    draft = Draft.objects.first()
    assert draft is not None and draft.is_internal_preview and draft.status == "pending"
    label = next(f for f in draft.provenance if f["field"] == "selection")
    assert "Estimated research rank 1" in label["value"] and "not verified" in label["value"]


def test_changed_research_changes_who_is_selected(employers, save, preview):
    first, last = employers(2)
    _, old = save([*researched(first), *researched(last, "high")])
    before = list(old.research_ranks.values())
    frozen = list(old.results.values())
    assert chosen(preview(limit=1)[1]) == [last]
    _, new = save([*researched(first, "high"), *researched(last)])
    assert new != old
    # The dated figure for the last one stays on file, but today's facts decide the new order.
    assert chosen(preview(limit=1)[1]) == [first]
    assert list(old.research_ranks.values()) == before
    assert list(old.results.values()) == frozen
    assert chosen(preview(limit=1, run=str(old.pk))[1]) == [last]


def test_the_saved_order_cannot_be_changed_or_deleted(employers, save):
    (only,) = employers(1)
    _, run = save(researched(only))
    rank = run.research_ranks.get()
    with pytest.raises(ValidationError):
        rank.save()
    with pytest.raises(ValidationError):
        ResearchRank.objects.all().delete()
    table = ResearchRank._meta.db_table
    for statement in (f"UPDATE {table} SET rank = 9", f"DELETE FROM {table}"):  # noqa: S608
        with pytest.raises(DatabaseError, match="immutable"), connection.cursor() as cursor:
            cursor.execute(statement)


def test_ties_are_explained(employers, save, preview):
    ids = employers(4)
    text, run = save([row for site in ids for row in researched(site)])
    assert {r.tied for r in run.research_ranks.all()} == {4}
    text, rows = preview(limit=2)
    assert chosen(rows) == ids[:2]
    assert "2 more companies have the same estimate as the last one chosen" in text
    assert "by identifier, not by merit" in text


def test_names_never_replace_a_missing_ranking(employers, save, preview, campaign):
    ids = employers(3)
    save([row for site in ids for row in researched(site)])
    run_campaign(campaign, "research")  # A newer run without a research order.
    with pytest.raises(CommandError, match="rank_research"):
        preview(limit=2)
    assert Draft.objects.count() == 0


def test_a_tie_without_any_research_order_drafts_nothing(employers, save, preview, campaign):
    ids = employers(3)
    save([row for site in ids for row in researched(site)])
    other = Campaign.objects.get(pk=campaign.pk)
    other.pk, other.version = None, "no-order"
    other.save(force_insert=True)
    run = run_campaign(other, "research")
    assert run.results.count() == 3
    with pytest.raises(CommandError, match="share the last place"):
        preview(limit=1, run=str(run.pk))
    assert Draft.objects.count() == 0
    preview(limit=3, run=str(run.pk))  # Nobody is left out, so no name decides anything.
    assert Draft.objects.exists()


# --- shortfalls ----------------------------------------------------------------------------


def test_the_shortfall_is_reported_and_never_filled(employers, save, preview):
    ready, incomplete, other = employers(3)
    facts = [
        *researched(ready),
        fact(incomplete, "site_staff", "300"),
        *researched(other, "high", role="Personalleiterin"),
    ]
    save(facts)
    text, rows = preview()
    # The other contact works in HR, so that text is written to the role. A person must find
    # the office manager first.
    assert set(chosen(rows)) == {ready, other}
    recipients = {row["recipient"] for row in rows if row["site_id"] == other}
    assert recipients == {"the role only, find the person first"}
    assert "Shortfall: 8" in text
    assert "Left out, research incomplete: 1" in text
    assert "Written to the role, no person known for Office Manager: 1" in text


def test_a_persona_without_copy_stops_with_a_clear_message(employers, save, preview, campaign):
    (only,) = employers(1)
    campaign.persona = "HR Manager"
    campaign.save()
    save(researched(only, role="Personalleiterin"))
    assert ResearchRank.objects.get().persona_contact
    with pytest.raises(CommandError, match="No approved copy for persona HR Manager"):
        preview()


def test_a_managing_director_is_a_possible_contact_without_authority(employers, save, campaign):
    (only,) = employers(1)
    campaign.persona = "Managing Director"
    campaign.save()
    _, run = save(researched(only, role="Geschäftsführerin"))
    rank = run.research_ranks.get()
    assert (rank.group, rank.persona_contact) == ("ready", True)
    assert Contact.objects.get().lunch_authority == "unconfirmed"
    assert "buyer authority" in rank.missing
    assert not rank.result.qualified


def test_a_director_known_only_from_the_legal_notice_is_not_a_contact(employers, save, campaign):
    (only,) = employers(1)
    campaign.persona = "Managing Director"
    campaign.save()
    facts = researched(only, role="Geschäftsführerin")
    facts[2]["source_url"] = "https://example.com/impressum"
    _, run = save(facts)
    rank = run.research_ranks.get()
    assert (rank.group, rank.persona_contact) == ("incomplete", False)


# --- evidence ------------------------------------------------------------------------------


def test_facts_arrive_with_their_source_date_scope_and_true_status(employers, save):
    (only,) = employers(1)
    facts = [
        *researched(only, "high"),
        fact(only, "site_staff", "100-200", source_url="https://example.com/range"),
        fact(only, "site_staff", "900", scope="company", source_url="https://example.com/all"),
        fact(only, "signal", MOVE, scope="city", event_date="2026-11", excerpt="Umzug"),
        fact(only, "canteen", "yes", scope="company"),
        fact(only, "buyer_authority", "yes", person="Erika Beispiel"),
    ]
    text, _ = save(facts)
    rows = {(e.field, e.value, e.scope): e for e in Evidence.objects.all()}
    assert {e.confidence for e in rows.values()} == {"reported"}
    staff = rows["site_staff", "80", "site"]
    assert (staff.source_url, staff.excerpt) == ("https://example.com/a", "Beispieltext")
    assert (staff.event_date, staff.checked_on) == (date(2026, 4, 1), date(2026, 12, 27))
    assert ("city_staff_band", "100-200", "site") in rows
    assert ("site_staff", "900", "group") in rows
    assert ("canteen", "yes", "group") in rows
    move = rows["signal", MOVE, "city"]
    assert (move.event_date, move.date_as_published) == (None, "2026-11")
    assert "Not imported: buyer_authority 1" in text
    assert "Erika" not in str(list(Evidence.objects.values()))
    assert Contact.objects.get().lunch_authority == "unconfirmed"


def test_an_import_never_verifies_or_accepts_anything(employers, save):
    (only,) = employers(1)
    facts = [
        *researched(only),
        fact(only, "canteen", "no"),
        fact(only, "attendance", "yes"),
        fact(only, "buyer_authority", "yes", person="Erika Beispiel"),
        fact(only, "signal", MOVE, event_date="2026-12-01"),
    ]
    _, run = save(facts)
    site = Site.objects.get()
    assert (site.site_staff, site.canteen, site.attendance_confirmed) == (None, "unknown", None)
    assert not Evidence.objects.filter(confidence="verified").exists()
    result = run.results.get()
    assert (float(result.score), result.eligibility, result.qualified) == (0, "review", False)


def test_importing_again_adds_nothing(employers, save):
    ids = employers(2)
    facts = [row for site in ids for row in researched(site)]
    save(facts)
    before = (Evidence.objects.count(), Contact.objects.count(), Site.objects.count())
    rows = list(Evidence.objects.values())
    save(facts)
    assert (Evidence.objects.count(), Contact.objects.count(), Site.objects.count()) == before
    assert list(Evidence.objects.values()) == rows


def test_an_import_keeps_verified_evidence_and_erased_people(employers, save):
    (only,) = employers(1)
    save(researched(only))
    checked = Evidence.objects.get(field="site_staff")
    checked.confidence, checked.excerpt = "verified", "Von einer Person geprüft"
    checked.save()
    Contact.objects.all().delete()
    save(researched(only, "high"))
    checked.refresh_from_db()
    assert (checked.confidence, checked.excerpt) == ("verified", "Von einer Person geprüft")
    assert Contact.objects.count() == 0


def rename(name):
    """As a person does it in the admin."""
    contact = Contact.objects.get()
    contact.name = name
    contact.save()


@pytest.mark.parametrize("erase", [False, True])
@pytest.mark.parametrize(
    "again", [{"source_url": "https://example.com/other"}, {"role": "Leitung Office Management"}]
)
def test_the_old_spelling_never_returns_from_elsewhere(employers, save, again, erase):
    first, last = employers(2)
    Candidate.objects.update(name="Ahorn GmbH")  # Two places of one company.
    save([person(first)])
    rename("ERIKA Beispiel")
    assert not ErasedContact.objects.exists()  # Only capitals changed.
    rename("Erika Beispielhaft")
    if erase:
        Contact.objects.get().delete()
    save([person(first, **again), person(last)])
    names = set(Contact.objects.values_list("name", flat=True))
    assert names == (set() if erase else {"Erika Beispielhaft"})


def test_a_corrected_name_stays_corrected_after_another_import(employers, save):
    (only,) = employers(1)
    save([person(only)])
    rename("Erika Beispielhaft")
    text, _ = save([person(only)])
    assert Contact.objects.get().name == "Erika Beispielhaft"
    assert "Not imported: contact 1" in text and "Erika" not in text
    text, _ = save([person(only, name="Erika Beispielhaft")])
    assert "Not imported" not in text


HOME = "https://ahorn.example/"


def test_reading_the_website_again_keeps_imported_facts(campaign, employers, save):
    (only,) = employers(1, website=HOME)
    run = DiscoveryRun.objects.get()
    run.sample = {"seed": 1, "population": 1, "ids": [only]}
    run.save()
    facts = researched(only, source_url=HOME)
    facts.append(fact(only, "signal", MOVE, scope="city", source_url=HOME, event_date="2026-12-01"))
    save(facts)
    before = list(Evidence.objects.order_by("pk").values())
    # The page repeats the imported 80 in other words and adds a figure of its own.
    text = "Am Standort Nürnberg arbeiten {} Beschäftigte."
    pages = {HOME: f"<p>{text.format(80)}</p><p>{text.format(95)}</p>"}
    audit_sample(run, FakeWeb(pages))
    assert list(Evidence.objects.filter(pk__in=[r["pk"] if "pk" in r else r["id"] for r in before])
                .order_by("pk").values()) == before  # fmt: skip
    assert Evidence.objects.filter(value="95").exists()
    # What the reader itself found is still replaced when the page changes.
    audit_sample(run, FakeWeb({HOME: "<p>Am Standort Nürnberg arbeiten 97 Beschäftigte.</p>"}))
    assert not Evidence.objects.filter(value="95").exists()
    assert Evidence.objects.filter(value="97").exists()


def test_a_problem_saves_nothing(employers, save, campaign):
    (only,) = employers(1)
    facts = [*researched(only), fact(only, "canteen", "yes", source_url="https://a b")]
    with pytest.raises(CommandError):
        save(facts)
    assert (Site.objects.count(), Evidence.objects.count(), CampaignRun.objects.count()) == (0,) * 3


def test_ranking_without_saving_still_changes_nothing(employers, save):
    (only,) = employers(1)
    save(researched(only), save=False)
    assert (Site.objects.count(), CampaignRun.objects.count()) == (0, 0)


# --- cities and campaigns ------------------------------------------------------------------


@pytest.fixture
def second_campaign(campaign):
    def make(version="second", **values):
        other = Campaign.objects.get(pk=campaign.pk)
        other.pk, other.version = None, version
        for name, value in values.items():
            setattr(other, name, value)
        other._state.adding = True
        other.save()
        return other

    return make


def test_another_city_starts_without_the_old_companies(employers, save, preview, campaign):
    (only,) = employers(1)
    save(researched(only))
    campaign.city = campaign.source_city = "Fürth"
    campaign.save()
    with pytest.raises(CommandError, match="unknown site_id"):
        save(researched(only))
    with pytest.raises(CommandError, match="Fürth"):
        preview()
    assert Draft.objects.count() == 0


def test_two_campaigns_keep_their_own_candidates(campaign, second_campaign, extract):  # noqa: F811
    path = extract((10, 0.01, office("Alpha GmbH")), (11, 0.02, office("Beta GmbH", number="2")))
    first = discover(campaign, path)
    Candidate.objects.filter(run=first).update(audit={"website": "read"})
    saved = list(first.candidates.values())
    other = second_campaign()
    second = discover(other, path)
    assert list(first.candidates.values()) == saved
    assert [c.candidate_id for c in second.candidates.all()] == ["osm-n10", "osm-n11"]
    again = discover(campaign, path)
    assert again.candidates.count() == 2 and second.candidates.count() == 2
    assert Candidate.objects.count() == 4


def test_a_changed_city_keeps_the_candidates_of_the_old_one(campaign, extract):  # noqa: F811
    rows = [(10, 0.01, office("Alpha GmbH")), (11, 0.02, office("Beta GmbH", city="Fürth"))]
    first = discover(campaign, extract(*rows))
    campaign.city = "Fürth"
    campaign.save()
    second = discover(campaign, extract(*rows, city="Fürth", name="other"))
    assert (first.candidates.count(), second.candidates.count()) == (2, 2)
    status = {c.candidate_id: c.status for c in second.candidates.all()}
    assert status == {"osm-n10": "nearby_city", "osm-n11": "employer"}


def test_two_campaigns_rank_and_draft_apart(
    campaign, second_campaign, employers, save, preview, extract  # noqa: F811
):  # fmt: skip
    first, last = employers(2)
    _, old = save([*researched(first), *researched(last, "high")])
    other = second_campaign()
    run = DiscoveryRun.objects.create(
        campaign=other, city=other.city, region=other.region, radius_km=25, source={}
    )
    item = Candidate.objects.get(candidate_id=first)
    item.pk, item.run, item.campaign = None, run, other
    item._state.adding = True
    item.save()
    _, new = save(researched(first), campaign=other.version)
    assert [r.result.site_ref for r in new.research_ranks.all()] == [first]
    assert chosen(preview(campaign=other.version)[1]) == [first]
    assert chosen(preview(campaign=campaign.version)[1]) == [last, first]
    assert old.research_ranks.count() == 2
    with pytest.raises(CommandError, match="Choose one campaign"):
        preview()


def test_a_company_in_two_areas_is_ranked_in_both(
    campaign, second_campaign, employers, save, places  # noqa: F811
):  # fmt: skip
    (only,) = employers(1, city="Fürth", status="nearby_city")
    save(researched(only))
    other = second_campaign(city="Fürth", source_city="Fürth")
    run = DiscoveryRun.objects.create(
        campaign=other, city="Fürth", region=other.region, radius_km=25, source={}
    )
    item = Candidate.objects.get()
    item.pk, item.run, item.campaign, item.search_city = None, run, other, "Fürth"
    item._state.adding = True
    item.save()
    before = Site.objects.values().get()
    _, new = save(researched(only), campaign=other.version)
    assert [r.result.site_ref for r in new.research_ranks.all()] == [only]
    assert Site.objects.values().get() == before


@pytest.mark.parametrize("corrected", [False, True])
def test_a_second_campaign_respects_what_a_person_did_to_a_manager(
    campaign, second_campaign, extract, corrected  # noqa: F811
):  # fmt: skip
    home = "https://alpha.example/"
    pages = {
        home: '<a href="/impressum">Impressum</a>',
        home + "impressum": "<p>Alpha GmbH, Teststraße 1</p><p>Geschäftsführer: Max Muster</p>",
    }
    path = extract((10, 0.01, office("Alpha GmbH", website=home)))
    for number, owner in enumerate((campaign, second_campaign())):
        run = discover(owner, path)
        run.sample = {"seed": 1, "population": 1, "ids": ["osm-n10"]}
        run.save()
        promote_sample(run)
        audit_sample(run, FakeWeb(pages))
        assert Contact.objects.count() == (1 if number == 0 or corrected else 0)
        review = Candidate.objects.get(campaign=owner).audit["review"]
        assert ("names another manager" in review) is (corrected and number == 1)
        assert "Max" not in review
        if corrected:
            rename("Maxi Muster")
        else:
            Contact.objects.all().delete()


def test_the_summary_uses_the_newest_run(employers, save, campaign, tmp_path):
    """Run identifiers are random, so the highest one says nothing about time."""
    import json

    (only,) = employers(1)
    save(researched(only))
    company = Site.objects.get(site_id=only).company
    for number in range(8):
        Site.objects.create(
            data_class="research", site_id=f"extra-{number}", company=company,
            city=campaign.city, search_city=campaign.city,
        )  # fmt: skip
        run_campaign(campaign, "research")
        save(researched(only), save=False)
        report = json.loads((tmp_path / f"r{number + 1}" / "summary.json").read_text())
        assert report["crm_rows_in_latest_run"] == number + 2


def test_synthetic_companies_never_enter_the_research_order(synthetic, places, save, preview):  # noqa: F811
    places("osm-n1", address="Testweg 1")
    _, run = save(researched("osm-n1"))
    assert {r.site.data_class for r in run.results.all()} == {"research"}
    assert run.research_ranks.count() == run.results.count() == 1
    run_campaign(synthetic, "synthetic")
    assert {r["site_id"] for r in preview()[1]} == {"osm-n1"}


# --- independent review of the import ------------------------------------------------------

LEGAL = {
    HOME: '<a href="/impressum">Impressum</a>',
    HOME + "impressum": "<p>Ahorn GmbH, Testweg 1</p><p>Geschäftsführer: Max Muster</p>",
}


def audited(names, pages, **options):
    run = DiscoveryRun.objects.get()
    run.sample = {"seed": 1, "population": len(names), "ids": names}
    run.save()
    promote_sample(run)
    audit_sample(run, FakeWeb(pages), **options)


def person(site, name="Erika Beispiel", role="Office Manager", **values):
    return fact(site, "contact", role, person=name, **values)


@pytest.mark.parametrize(
    "again",
    [
        {"source_url": "https://example.com/other"},
        {"scope": "company"},
        {"role": "Leitung Office Management"},
        {"name": "  erika   BEISPIEL "},
    ],
)
def test_an_erased_person_does_not_come_back_in_other_words(employers, save, again):
    (only,) = employers(1)
    save([person(only)])
    assert Contact.objects.count() == 1
    Contact.objects.all().delete()
    save([person(only, **again)])
    assert Contact.objects.count() == 0


def test_an_erased_person_does_not_come_back_through_another_site(employers, save):
    first, last = employers(2)
    Candidate.objects.update(name="Ahorn GmbH")
    save([person(first)])
    Contact.objects.get().delete()
    save([person(first), person(last)])
    assert Site.objects.get(site_id=last).company == Site.objects.get(site_id=first).company
    assert Contact.objects.count() == 0


def test_the_reader_and_the_import_respect_each_others_erasures(employers, save):
    first, last = employers(2, website=HOME)
    manager = {"name": "Max Muster", "role": "Geschäftsführer"}
    save([person(first, **manager)])
    Contact.objects.all().delete()
    audited([first], LEGAL)
    assert Contact.objects.count() == 0
    assert "removed" in Candidate.objects.get(candidate_id=first).audit["review"]
    # The other way round, for a company nobody has erased anything from.
    notice = LEGAL[HOME + "impressum"].replace("Ahorn", "Birke").replace("weg 1", "weg 2")
    audited([last], {**LEGAL, HOME + "impressum": notice})
    assert Contact.objects.count() == 1
    Contact.objects.all().delete()
    save([person(last, **manager)])
    assert Contact.objects.count() == 0


def test_an_erasure_keeps_no_name_and_blocks_nobody_else(employers, save):
    from crm.models import ErasedContact

    (only,) = employers(1)
    save([person(only)])
    Contact.objects.all().delete()
    assert not any("eispiel" in str(row) for row in ErasedContact.objects.values())
    save([person(only, name="Max Muster", source_url="https://example.com/b")])
    assert Contact.objects.get().name == "Max Muster"


def test_an_import_owns_a_fact_that_the_reader_found_later(employers, save):
    (only,) = employers(1, website=HOME)
    text = "<p>Am Standort Nürnberg arbeiten {} Beschäftigte.</p>"
    audited([only], {HOME: text.format(80)})
    row = Evidence.objects.get(field="site_staff")
    Evidence.objects.filter(pk=row.pk).update(checked_on=date(2027, 1, 5))
    save([fact(only, "site_staff", "80", source_url=HOME, scope=row.scope)])
    audited([only], {HOME: text.format(97)})
    assert Evidence.objects.filter(field="site_staff", value="80").exists()


@pytest.mark.parametrize(
    ("persona", "role"),
    [
        ("Managing Director", "Assistentin der Geschäftsführung"),
        ("Managing Director", "Referent des Vorstands"),
        ("Office Manager", "Standortleiter"),
    ],
)
def test_a_similar_role_is_not_the_campaigns_persona(employers, save, campaign, persona, role):
    (only,) = employers(1)
    campaign.persona = persona
    campaign.save()
    _, run = save(researched(only, role=role))
    assert not run.research_ranks.get().persona_contact


def test_a_newer_run_without_an_order_does_not_replace_it_silently(
    employers, save, preview, campaign
):
    names = employers(2)
    _, ranked = save([row for name in names for row in researched(name)])
    run_campaign(campaign, "research")
    with pytest.raises(CommandError, match=str(ranked.pk)):
        preview()
    assert Draft.objects.count() == 0
    assert chosen(preview(run=str(ranked.pk))[1]) == names


def test_a_changed_official_result_is_reported(employers, save):
    (only,) = employers(1)
    save(researched(only))
    site = Site.objects.get()
    site.site_staff = 80
    site.save()
    Evidence.objects.filter(field="site_staff").update(confidence="verified")
    text, before = save(researched(only))
    assert "Official scores are unchanged." in text
    other = fact(only, "site_staff", "100", source_url="https://example.com/b")
    text, after = save([*researched(only), other])
    assert after.results.get().score < before.results.get().score
    assert "unchanged" not in text
    assert f"Official result changed by a contradicting fact: {only}" in text


@pytest.mark.parametrize(("name", "value"), [("canteen", "No"), ("site_staff", "080"),
                                             ("site_staff", "85-85")])  # fmt: skip
def test_the_same_file_twice_adds_nothing_whatever_the_spelling(employers, save, name, value):
    (only,) = employers(1)
    save([fact(only, name, value)])
    text, _ = save([fact(only, name, value)])
    assert "New evidence records, all unverified: 0" in text
    assert Evidence.objects.count() == 1


def test_a_place_already_in_the_crm_keeps_its_record(employers, save, campaign):
    from crm.models import Company

    first, _ = employers(2)
    company = Company.objects.create(data_class="research", company_id="ahorn", name="Ahorn GmbH")
    site = Site.objects.create(
        data_class="research", site_id="ahorn-1", company=company,
        city=campaign.city, search_city=campaign.city, address="Testweg 1",
    )  # fmt: skip
    Candidate.objects.filter(candidate_id=first).update(
        status=Candidate.Status.KNOWN, match_of="ahorn-1"
    )
    _, run = save(researched(first))
    assert list(Site.objects.all()) == [site]
    assert run.research_ranks.get().result.site == site
    assert Evidence.objects.filter(site=site).exists()


def test_the_newest_spelling_of_a_city_decides(employers, campaign, places):  # noqa: F811
    from engines.lead_engine.discovery import candidates_of

    (only,) = employers(1)
    old = Candidate.objects.get()
    run = DiscoveryRun.objects.create(
        campaign=campaign, city=campaign.city.upper(), region=campaign.region,
        radius_km=25, source={},
    )  # fmt: skip
    old.pk, old.run, old.search_city, old.address = None, run, campaign.city.upper(), "Neu 1"
    old._state.adding = True
    old.save()
    assert [(c.candidate_id, c.address) for c in candidates_of(campaign)] == [(only, "Neu 1")]


def test_every_published_date_stays_on_file(employers, save):
    (only,) = employers(1)
    rows = [
        fact(
            only,
            "signal",
            MOVE,
            scope="city",
            event_date=day,
            excerpt=f"Umzug {n}",
            reported_on=seen,
        )  # fmt: skip
        for n, (day, seen) in enumerate(
            [("2026-04-01", ""), ("", "2026-12-03"), ("", "2026-12-04")]
        )
    ]
    save(rows)
    row = Evidence.objects.get(field="signal")
    assert row.event_date is None
    for day in ("2026-04-01", "2026-12-03", "2026-12-04"):
        assert day in row.date_as_published


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("contact", "Office Managerin Erika Beispiel"),
        ("contact", "Office Managerin, Frau Beispiel"),
        ("lunch_gap", "laut Erika Beispiel"),
        ("contact", "Office, erika@example.com"),
    ],
)
def test_a_name_in_a_value_is_refused_before_it_becomes_permanent(employers, save, name, value):
    (only,) = employers(1)
    rows = [person(only), fact(only, name, value, person="Erika Beispiel")]
    with pytest.raises(CommandError) as error:
        save(rows)
    assert "eispiel" not in str(error.value) and "example.com" not in str(error.value)
    assert name in str(error.value)
    assert (Evidence.objects.count(), CampaignRun.objects.count()) == (0, 0)


def test_a_name_in_an_address_or_quote_stays_only_with_the_contact(employers, save):
    (only,) = employers(1)
    page = "https://example.com/team/erika-beispiel"
    quote = "Ansprechpartnerin: Erika Beispiel. Frau Beispiel freut sich."
    rows = [person(only, source_url=page), fact(only, "attendance", "yes", excerpt=quote,
                                                source_url=page)]  # fmt: skip
    _, run = save(rows)
    assert Contact.objects.get().source_url == page
    kept = f"{list(Evidence.objects.values())} {list(run.results.values())}".lower()
    assert "beispiel" not in kept.replace("beispieltext", "")
    assert {e.source_url for e in Evidence.objects.all()} == {"https://example.com/"}
    save(rows)
    assert Evidence.objects.count() == 2


def test_an_unreadable_cell_is_not_repeated(employers, save):
    (only,) = employers(1)
    with pytest.raises(CommandError, match="Row 1") as error:
        save([fact(only, "attendance", "yes", checked_on="Erika Beispiel")])
    assert "Erika" not in str(error.value)


def test_an_approval_belongs_to_one_campaign(
    employers, save, preview, campaign, second_campaign, admin_user
):
    (only,) = employers(1)
    save(researched(only))
    preview(campaign=campaign.version)
    Draft.objects.update(status="approved", reviewed_by=admin_user, reviewed_at=timezone.now())
    other = second_campaign()
    run = DiscoveryRun.objects.create(
        campaign=other, city=other.city, region=other.region, radius_km=25, source={}
    )
    item = Candidate.objects.get()
    item.pk, item.run, item.campaign = None, run, other
    item._state.adding = True
    item.save()
    save(researched(only), campaign=other.version)
    _, rows = preview(campaign=other.version)
    assert {r["status"] for r in rows} == {"pending"}
    again = {r["status"] for r in preview(campaign=campaign.version)[1]}
    assert again == {"approved"}


@pytest.mark.django_db(transaction=True)
def test_an_existing_database_learns_who_found_what(campaign):
    """Rows from before the change: only what the reader provably found becomes replaceable."""
    old = [("crm", "0004_block_history_deletion"), ("discovery", "0001_initial")]
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    try:
        get = MigrationExecutor(connection).migrate(old).apps.get_model
        owner = get("crm", "Campaign").objects.get(pk=campaign.pk)
        run = get("discovery", "DiscoveryRun").objects.create(
            campaign=owner, city=owner.city, region=owner.region, radius_km=25, source={}
        )
        get("discovery", "Candidate").objects.create(
            candidate_id="osm-n1", run=run, name="Ahorn GmbH", audit={"pages": {"imprint": HOME}}
        )
        company = get("crm", "Company").objects.create(
            data_class="research", company_id="ahorn", name="Ahorn GmbH"
        )
        site = get("crm", "Site").objects.create(
            data_class="research", site_id="osm-n1", company=company, search_city=owner.city
        )
        for value, url, confidence in (
            ("80", HOME, "reported"),
            ("90", HOME, "verified"),
            ("95", "https://other.example/", "reported"),
        ):
            get("crm", "Evidence").objects.create(
                site=site, field="site_staff", value=value, scope="city", source_url=url,
                confidence=confidence, checked_on=date(2026, 12, 1),
            )  # fmt: skip
    finally:
        MigrationExecutor(connection).migrate(latest)
    assert dict(Evidence.objects.values_list("value", "origin")) == {
        "80": "read", "90": "imported", "95": "imported",
    }  # fmt: skip
    item = Candidate.objects.get()
    assert (item.campaign, item.search_city) == (campaign, campaign.city)


def test_automatic_signals_reach_the_ranking(employers, save, tmp_path):
    first, last = employers(2)
    findings = tmp_path / "direct_findings.csv"
    columns = (
        "employer_id,url,source_type,field,value,scope,event_date,reported_on,quote,checked_on"
    )
    row = "{},https://b.example/news,press,signal,{},city,{},,Neues Büro bezogen.,2026-12-26"
    old, new = (row.format(last, MOVE, day) for day in ("2025-01-01", "2026-12-01"))
    findings.write_text("\n".join([columns, new, old]))
    facts = [*researched(first), *researched(last)]
    _, plain = save(facts)
    assert plain.research_ranks.first().result.site_ref == first
    text, run = save(facts, signals=str(findings))
    best = run.research_ranks.first()
    assert (best.result.site_ref, float(best.points)) == (last, 44)
    assert f"Signal left out: {last}: {MOVE}: old" in text
    assert Evidence.objects.get(field="signal").confidence == "reported"
    for broken in ("nothing\n1", columns + "\n" + row.format(last, MOVE, "soon")):
        findings.write_text(broken)
        with pytest.raises(CommandError, match="direct_findings.csv"):
            save(facts, signals=str(findings))


def test_the_reader_leaves_names_out_of_evidence_and_addresses(employers):
    (only,) = employers(1, website=HOME)
    page = HOME + "karriere/erika-beispiel"
    audited(
        [only],
        {
            HOME: '<a href="/karriere/erika-beispiel">Karriere</a>',
            page: "<p>Erika Beispiel, HR Manager</p><p>Frau Beispiel sagt: In Nürnberg arbeiten "
            "120 Beschäftigte.</p><p>Erika Beispiel: Wir bieten einen Essenszuschuss.</p>",
        },
        extra_pages=5,
    )
    assert Contact.objects.get().source_url == page  # The contact can be erased as a whole.
    rows = list(Evidence.objects.exclude(field="listed_address"))
    assert {row.value for row in rows} >= {"120"}
    kept = " ".join(f"{r.value} {r.excerpt} {r.source_url}" for r in rows)
    kept += json.dumps(Candidate.objects.get().audit, ensure_ascii=False)
    assert "beispiel" not in kept.casefold().replace("ahorn.example", "")


def test_the_saved_places_have_no_holes(employers, save, places):  # noqa: F811
    """Places of the map without any research are not in the run, so they take no number."""
    first, second = employers(2)
    places("osm-n0", address="Testweg 9")
    _, run = save([*researched(first), fact(second, "site_staff", "60")])
    ranks = list(run.research_ranks.order_by("rank").values_list("rank", flat=True))
    assert ranks == list(range(1, len(ranks) + 1))
