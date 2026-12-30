"""One saved order per run: it follows the persona and the weights, explains itself, and sorts the
drafts. All employers are invented, and the points are added up by hand.

Weights of the shipped campaign: size 20, lunch gap 25, office days 15, signals 20, buyer 10,
delivery 10. An undated headcount earns 0.7 of the size, a dated one all of it. A contact with
another role than the campaign's persona earns 0.2 of the buyer.
"""

import json
import re
from datetime import date, timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.management import CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from crm.models import Campaign, CampaignRun, Company, Contact, Evidence, ScoreResult, Site
from discovery.models import ResearchRank
from engines.lead_engine.scoring import score_site
from engines.lead_engine.shortlist import _said_of_another
from engines.lead_engine.signals import closing_day
from engines.lead_engine.verification import build_facts
from outreach.models import Draft
from planning.refresh import refresh
from tests.integration.test_research_order import (  # noqa: F401
    employers,
    private_folder,
    researched,
    save,
)
from tests.regression.test_research_shortlist import (  # noqa: F401
    MOVE,
    VACANCY,
    fact,
    places,
)
from tests.regression.test_research_shortlist import rank as ranked  # noqa: F401

TODAY = date(2026, 12, 27)
ROLES = {
    "HR": "Personalleiterin",
    "Office Manager": "Office Managerin",
    "Facility Manager": "Facility Managerin",
    "CFO": "CFO",
    "Managing Director": "Geschäftsführerin",
    "Procurement": "Leiterin Einkauf",
}


@pytest.fixture(autouse=True)
def one_day(monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *_: TODAY)


def rerank(**changes) -> CampaignRun:
    campaign = Campaign.objects.get()
    for name, value in changes.items():
        setattr(campaign, name, value)
    campaign.save()
    return refresh(campaign).run


def order(run) -> list[tuple[str, float]]:
    return [
        (r.result.site_ref, float(r.points)) for r in ResearchRank.objects.filter(run=run).all()
    ]


def part(run, site, factor) -> float:
    why = ResearchRank.objects.filter(run=run).get(result__site_ref=site).why
    return next((f["points"] for f in why["facts"] if f["factor"] == factor), 0)


def test_the_persona_changes_the_buyer_and_only_then_the_order(employers, save):  # noqa: F811
    hr, cfo, both = employers(3)
    with_both = [
        *researched(both, role="Personalleiterin"),
        fact(both, "contact", "CFO", person="Rita Rechner", source_url="https://example.com/b"),
    ]
    save([*researched(hr, role="Personalleiterin"), *researched(cfo, role="CFO"), *with_both])
    # Size 14, delivery 10, buyer 10 or 2. Celesta has a contact for both personas.
    first, second = rerank(persona="HR"), rerank(persona="CFO")
    assert order(first)[:2] == [(hr, 34), (both, 34)]
    assert order(second) == [(cfo, 34), (both, 34), (hr, 26)]
    assert (part(first, hr, "buyer"), part(second, hr, "buyer")) == (10, 2)
    assert part(first, both, "buyer") == part(second, both, "buyer") == 10
    gaps = {
        row["result__site_ref"]: row["why"]
        for row in ResearchRank.objects.filter(run=second).values("result__site_ref", "why")
    }
    named = [gap["values"] for gap in gaps[hr]["gaps"] if gap["factor"] == "buyer"]
    assert named == [{"persona": "CFO"}] and "buyer" not in str(gaps[cfo]["gaps"])
    assert order(first) == order(CampaignRun.objects.get(pk=first.pk))  # The first run stays.


def test_the_persona_changes_the_points_but_not_the_order_where_nobody_fits_better(employers, save):  # noqa: F811
    first, last = employers(2)
    rows = [f for s in (first, last) for f in researched(s, role="Personalleiterin")]
    save([*rows, fact(first, "attendance", "yes")])
    # 15 more for the office days. 14 + 10 + 10 for HR, and 2 instead of the last 10 for the CFO.
    hr, cfo = rerank(persona="HR"), rerank(persona="CFO")
    assert order(hr) == [(first, 49), (last, 34)]
    assert order(cfo) == [(first, 41), (last, 26)]


def test_on_site_work_is_not_called_office_days(employers, save, admin_client):  # noqa: F811
    (site,) = employers(1)
    save([*researched(site), fact(site, "attendance", "yes")])  # Shifts in a plant count as well.
    url = f"/api/v1/leads/{rerank().pk}/"

    def reasons():
        return [f["text"] for f in admin_client.get(url).json()["top"][0]["facts"]]

    assert "on-site work is documented" in reasons()
    admin_client.cookies["lang"] = "de"
    assert "Arbeit vor Ort ist belegt" in reasons()


def test_an_office_without_a_fitting_contact_never_overtakes_a_ready_one(employers, save):  # noqa: F811
    first, last = employers(2)
    rows = [*researched(first, role="Personalleiterin"), *researched(last, role="Recruiterin")]
    rows.append(fact(last, "canteen", "no"))
    save(rows)
    assert [s for s, _ in order(rerank(persona="CFO"))][0] == first  # Only it is ready.
    assert [s for s, _ in order(rerank(persona="Managing Director"))][0] == first


@pytest.mark.parametrize("persona", ROLES)
def test_every_persona_finds_its_own_contact(employers, save, persona):  # noqa: F811
    sites = employers(6)
    save(
        [f for s, role in zip(sites, ROLES.values(), strict=True) for f in researched(s, role=role)]
    )
    run = rerank(persona=persona)
    best = ResearchRank.objects.filter(run=run)[0]
    assert best.result.site_ref == sites[list(ROLES).index(persona)]
    assert (best.tied, float(best.points), best.persona_contact) == (1, 34, True)
    assert ResearchRank.objects.filter(run=run).filter(persona_contact=True).count() == 1


def test_a_contact_with_another_role_does_not_hide_the_one_that_makes_it_ready(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(
        [
            *researched(site),  # An office manager.
            fact(site, "contact", "CFO", person="Rita Rechner", source_url="https://example.com/b"),
        ]
    )
    for persona in ROLES:
        assert ResearchRank.objects.filter(run=rerank(persona=persona)).get().group == "ready", (
            persona
        )


def test_a_recruiter_is_no_buyer(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(researched(site, role="Recruiterin"))
    run = rerank(persona="HR")
    rank = ResearchRank.objects.filter(run=run).get()
    assert (part(run, site, "buyer"), rank.persona_contact, rank.group) == (0, False, "incomplete")
    assert not run.results.get().qualified


def test_a_contact_for_the_whole_company_counts_and_one_of_the_group_does_not(
    employers,  # noqa: F811
    save,  # noqa: F811
):
    company, group = employers(2)
    for site, scope in ((company, "company"), (group, "group")):
        rows = researched(site, role="Personalleiterin")
        rows[2]["scope"] = scope
        save(rows)
    run = rerank(persona="HR")  # Read back from the CRM.
    assert part(run, company, "buyer") == 10
    assert part(run, group, "buyer") == 1  # Half of another role's 0.2, and no match.
    assert ResearchRank.objects.filter(run=run).get(persona_contact=True).result.site_ref == company


def test_a_weight_changes_factor_order_reasons_and_drafts_alike(
    employers,  # noqa: F811
    save,  # noqa: F811
    admin_client,
):
    buyer, moved = employers(2)
    save(
        [
            *researched(buyer, role="Personalleiterin"),
            *researched(moved, role="Office Managerin"),
            fact(moved, "signal", MOVE, event_date="2026-12-01"),
        ]
    )
    before = rerank(persona="HR")
    # 14 + 10 + 10 = 34 against 14 + 10 + 2 + half of 20 = 36.
    assert order(before) == [(moved, 36), (buyer, 34)]
    after = rerank(weight_buyer=28, weight_signals=2)
    # 14 + 10 + 28 = 52 against 14 + 10 + 5.6 + 1 = 30.6.
    assert order(after) == [(buyer, 52), (moved, 30.6)]
    assert ResearchRank.objects.filter(run=after)[0].why["facts"][0]["factor"] == "buyer"
    for run in (before, after):
        saved = [r.result.company_name for r in ResearchRank.objects.filter(run=run).all()]
        page = admin_client.get(f"/api/v1/leads/{run.pk}/").json()
        drafts = admin_client.get(f"/api/v1/outreach/?run={run.pk}").json()
        assert [row["name"] for row in page["employers"]] == saved
        assert [row["name"] for row in page["top"]] == saved
        assert [item["employer"] for item in drafts["sequences"]] == saved
        assert [item["rank"] for item in drafts["sequences"]] == [1, 2]


def test_ties_are_named_and_stay_in_place(employers, save, admin_client):  # noqa: F811
    sites = employers(3)
    save([f for s in reversed(sites) for f in researched(s, role="Personalleiterin")])
    runs = [rerank(persona="HR") for _ in range(2)]
    assert [s for s, _ in order(runs[0])] == [s for s, _ in order(runs[1])] == sites
    top = admin_client.get(f"/api/v1/leads/{runs[1].pk}/").json()["top"]
    assert [row["tied"] for row in top] == [3, 3, 3]


@pytest.mark.parametrize(
    ("quote", "counts"),
    [
        ("150 Mitarbeitende an unserem Standort in Zirndorf bei Nürnberg", False),
        ("Around 150 people work at our plant in Leipzig", False),
        ("150 Mitarbeitende an unserem Standort in Nürnberg", True),
        ("150 people at our office in Nuremberg", True),
        ("150 Mitarbeitende am Hauptsitz in Nürnberg-Langwasser", True),
        ("150 Mitarbeitende. Standorte in Zirndorf und Nürnberg", True),
        ("Mit Sitz in Deutschland, 150 Mitarbeitende hier im Haus", True),
        ("150 Beschäftigte", True),
    ],
)
def test_staff_of_another_town_do_not_count_here(ranked, places, quote, counts):  # noqa: F811
    places("a")
    places("b")
    rows = [fact("a", "site_staff", "150", excerpt=quote), fact("b", "site_staff", "150")]
    found, _, _ = ranked(rows)
    assert ("site headcount" not in found["a"]["missing"]) is counts
    assert "site headcount" not in found["b"]["missing"]
    assert ("another place" in found["a"]["facts_not_used"]) is not counts


def test_a_closed_office_is_out_and_its_sister_is_not(employers, save):  # noqa: F811
    closed, open_, later = employers(3)
    rows = [f for s in (closed, open_, later) for f in researched(s)]
    save(rows)
    rows += [
        fact(closed, "closed", "yes", event_date="2025-03-31"),
        fact(open_, "closed", "yes", scope="company"),  # Somewhere, but not known to be here.
        fact(later, "closed", "yes", event_date="2027-06-30"),
    ]
    save(rows)
    run = rerank()
    groups = {r.result.site_ref: r.group for r in ResearchRank.objects.filter(run=run).all()}
    assert groups == {closed: "rejected", open_: "ready", later: "ready"}
    assert not Draft.objects.filter(result__site_ref=closed).exists()
    assert Evidence.objects.filter(field="closed").count() == 3


def test_each_doubt_touches_only_its_own_factor(employers, save):  # noqa: F811
    plain, group, canteen, nameless, old, meal = employers(6)
    rows = [f for s in (plain, canteen, old, meal) for f in researched(s, role="Personalleiterin")]
    rows += researched(group, role="Personalleiterin")
    rows[-3]["scope"] = "group"  # Staff of the whole group.
    rows += researched(nameless, role="Personalleiterin")
    rows[-1]["person"] = ""
    rows += [
        fact(canteen, "canteen", "yes"),
        fact(old, "signal", VACANCY, event_date="2026-01-01"),
        fact(meal, "canteen", "Zuschuss zum Essen in einer öffentlichen Kantine"),
    ]
    save(rows)
    run = rerank(persona="HR")
    points = dict(order(run))
    assert points[plain] == points[old] == points[meal] == 34
    assert points[group] == 20  # Without the size.
    assert points[canteen] == 9  # A canteen on this site costs what a lunch gap would earn.
    assert points[nameless] == 24  # Without the buyer.


def test_a_saved_run_keeps_its_order_and_its_reasons(employers, save, admin_client):  # noqa: F811
    first, last = employers(2)
    save([*researched(first, role="Personalleiterin"), *researched(last)])
    run = rerank(persona="HR")

    def shown():
        page = admin_client.get(f"/api/v1/leads/{run.pk}/").json()
        drafts = admin_client.get(f"/api/v1/outreach/?run={run.pk}").json()
        return page["top"], page["employers"], [s["employer"] for s in drafts["sequences"]]

    before = shown()
    Evidence.objects.filter(site__site_id=first).delete()
    Contact.objects.all().delete()
    rerank(persona="CFO", weight_buyer=25, weight_signals=5)
    assert shown() == before
    assert "Personalleiterin" in json.dumps(before, ensure_ascii=False)


def test_reasons_name_facts_sources_and_gaps_but_no_person(employers, save, admin_client):  # noqa: F811
    (site,) = employers(1)
    rows = researched(site, role="Personalleiterin")
    rows[0] |= {"event_date": "2026-04-01", "source_url": "https://example.com/size"}
    rows[2]["source_url"] = "https://example.com/team/erika-beispiel"
    save(rows)
    run = rerank(persona="HR")
    (row,) = admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"]
    # Size 20, buyer 10, delivery 10. Lost: lunch gap 25, signals 20, office days 15.
    assert (row["rank"], row["points"], row["tied"]) == (1, 40, 1)
    assert [f["factor"] for f in row["facts"]] == ["Size of the office", "Known buyer"]
    assert row["facts"][0]["source"] == "https://example.com/size"
    assert "80" in row["facts"][0]["text"] and "Personalleiterin" in row["facts"][1]["text"]
    assert row["gap"] == "canteen and lunch situation unknown"
    assert row["also"] == ["no current buying signal"]
    stored = ResearchRank.objects.get(run=run).why
    assert "beispiel" not in json.dumps(stored).casefold()
    admin_client.cookies["lang"] = "de"
    (row,) = admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"]
    assert row["gap"] == "Kantine und Mittagessen unbekannt"
    assert row["facts"][0]["factor"] == "Größe des Standorts"


def test_a_canteen_elsewhere_in_the_company_is_named_as_a_doubt(employers, save, admin_client):  # noqa: F811
    (site,) = employers(1)
    save([*researched(site), fact(site, "canteen", "yes", scope="company")])
    run = rerank()
    (row,) = admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"]
    assert row["gap"] == "the company has a canteen, but not known whether here"
    assert "lunch_gap" not in ResearchRank.objects.filter(run=run).get().points_by_part


def test_among_equals_the_one_with_a_doubt_about_a_canteen_comes_later(employers, save):  # noqa: F811
    doubtful, plain = employers(2)
    rows = [f for s in (doubtful, plain) for f in researched(s, role="Personalleiterin")]
    save([*rows, fact(doubtful, "canteen", "yes", scope="company")])
    run = rerank(persona="HR")
    assert order(run) == [(plain, 34), (doubtful, 34)]  # The points stay as they are.
    assert {rank.tied for rank in ResearchRank.objects.filter(run=run).all()} == {1}


def test_a_run_from_before_shows_its_order_without_invented_reasons(
    employers,  # noqa: F811
    save,  # noqa: F811
    admin_client,
):
    (site,) = employers(1)
    save(researched(site))
    other = CampaignRun.objects.get(pk=refresh(Campaign.objects.get()).run.pk)
    old = ResearchRank.objects.filter(run=other).get()
    with connection.cursor() as cursor:  # As a run that was saved before this version.
        cursor.execute("DROP TRIGGER discovery_researchrank_immutable")
    ResearchRank.objects.filter(pk=old.pk).update(why={})
    (row,) = admin_client.get(f"/api/v1/leads/{other.pk}/").json()["top"]
    assert (row["rank"], row["facts"], row["gap"]) == (1, [], None)


def test_the_top_ten_never_borrows_number_eleven(employers, save, admin_client, admin_user):  # noqa: F811
    first, unready, last = employers(3)
    rows = [*researched(first, role="Personalleiterin"), *researched(last)]
    rows.append(fact(unready, "site_staff", "90"))  # No contact and no address.
    save(rows)
    run = rerank(persona="HR")
    Draft.objects.filter(result__site_ref=first)[0].review(admin_user, approve=True)
    count = Draft.objects.count()
    again = rerank(persona="HR")
    assert Draft.objects.count() == count == 12  # Reused, not written twice.
    for saved in (run, again):
        page = admin_client.get(f"/api/v1/outreach/?run={saved.pk}").json()
        assert [item["rank"] for item in page["sequences"]] == [1, 2]
        statuses = [d["status"] for d in page["sequences"][0]["drafts"]]
        assert statuses.count("approved") == 1
        (gap,) = page["without_drafts"]
        assert (gap["rank"], gap["employer"]) == (3, "Birke GmbH")
        assert gap["reason"].startswith("not ready: ")
        steps = [(d["channel"], d["step"]) for d in page["sequences"][0]["drafts"]]
        for channel in ("email", "linkedin"):
            assert [step for name, step in steps if name == channel] == [1, 2, 3]
    listed = admin_client.get("/api/v1/leads/").json()["runs"]
    assert [(r["drafts"], r["approved"]) for r in listed[:2]] == [(12, 1), (12, 1)]


def test_an_old_run_is_not_reordered_by_a_later_one(employers, save, admin_client):  # noqa: F811
    hr, office = employers(2)
    save([*researched(hr, role="Personalleiterin"), *researched(office)])
    run = rerank(persona="HR")
    assert order(rerank(persona="Office Manager"))[0][0] == office
    page = admin_client.get(f"/api/v1/outreach/?run={run.pk}").json()
    assert [item["persona"] for item in page["sequences"]] == ["HR", "HR"]
    assert [item["employer"][:5] for item in page["sequences"]] == ["Ahorn", "Birke"]


def test_the_order_never_makes_a_lead(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(
        [
            *researched(site, role="Personalleiterin", points="high"),
            fact(site, "canteen", "no"),
            fact(site, "attendance", "yes"),
            fact(site, "signal", MOVE, event_date=str(TODAY - timedelta(days=9))),
            fact(site, "signal", VACANCY, event_date=str(TODAY - timedelta(days=9))),
        ]
    )
    run = rerank(persona="HR")
    assert order(run) == [(site, 100)]
    assert not run.results.get().qualified
    assert run.results.get().eligibility != "eligible"


def test_every_weight_reaches_the_points_and_the_reasons(employers, save, admin_client):  # noqa: F811
    good, canteen = employers(2)
    rows = [f for s in (good, canteen) for f in researched(s, role="Personalleiterin")]
    rows += [fact(good, "canteen", "no"), fact(good, "attendance", "yes")]
    save([*rows, fact(canteen, "canteen", "yes")])
    run = rerank(
        persona="HR",
        weight_local_size=10,
        weight_lunch_gap=40,
        weight_attendance=5,
        weight_signals=10,
        weight_buyer=15,
        weight_delivery=20,
    )
    # 7 + 40 + 5 + 15 + 20 = 87, and 7 + 15 + 20 - 40 = 2.
    assert order(run) == [(good, 87), (canteen, 2)]
    best, worst = admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"]
    assert [(f["points"], f["max"]) for f in best["facts"]] == [(40, 40), (20, 20)]
    assert best["gap"] == "no current buying signal"
    assert "canteen" in worst["gap"]


def test_the_first_ten_are_ten_and_a_gap_among_them_stays_a_gap(places, save, admin_client):  # noqa: F811
    sites = [f"osm-n{number}" for number in range(1, 13)]
    for number, site in enumerate(sites, 1):
        item = places(site, address=f"Testweg {number}")
        item.name = f"Firma {'ABCDEFGHIJKL'[number - 1]} GmbH"
        item.save()
    rows = [f for s in sites for f in researched(s, role="Personalleiterin")]
    # The last three have no headcount, so only nine are ready.
    save([f for f in rows if f["field"] != "site_staff" or f["site_id"] not in sites[9:]])
    run = rerank(persona="HR")
    top = admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"]
    assert [row["rank"] for row in top] == list(range(1, 11))
    answer = admin_client.get(f"/api/v1/outreach/?run={run.pk}").json()
    assert [row["rank"] for row in answer["sequences"]] == list(range(1, 10))
    assert [row["rank"] for row in answer["without_drafts"]] == [10]


@pytest.mark.parametrize("scope, points, fits", [("group", 25, False), ("company", 34, True)])
def test_a_group_contact_stays_one_when_the_address_holds_the_name(
    employers,  # noqa: F811
    save,  # noqa: F811
    scope,
    points,
    fits,
):
    (site,) = employers(1)
    rows = researched(site, role="Personalleiterin")
    rows[-1] |= {"scope": scope, "source_url": "https://example.com/team/erika-beispiel"}
    save(rows)
    rank = ResearchRank.objects.get(run=rerank(persona="HR"))
    # 14 + 10, and 10 for the buyer, of which a contact of the group earns a tenth.
    assert (float(rank.points), rank.persona_contact) == (points, fits)


def two_offices(places, save, *more, scope="company"):  # noqa: F811
    """One company with two offices, both ready through the contact of the company."""
    for number in (1, 2):
        item = places(f"osm-n{number}", address=f"Testweg {number}")
        item.name = "Ahorn GmbH"
        item.save()
    rows = [f for n in (1, 2) for f in researched(f"osm-n{n}", role="Personalleiterin")]
    for row in rows:
        if row["field"] == "contact":
            row["scope"] = scope
    save(rows)
    if more:  # Learned later: an office that was closed from the start is never taken in.
        save([*rows, *more])
    assert Company.objects.count() == 1
    return rerank(persona="HR")


@pytest.mark.parametrize(
    "closed_on, groups",
    [
        ("2026-12-27", {"osm-n1": "rejected", "osm-n2": "ready"}),  # Today.
        ("2026-12-28", {"osm-n1": "ready", "osm-n2": "ready"}),
    ],
)
def test_a_closure_stays_with_one_office_of_a_company(
    places,  # noqa: F811
    save,  # noqa: F811
    admin_client,
    closed_on,
    groups,
):
    run = two_offices(places, save, fact("osm-n1", "closed", "yes", event_date=closed_on))
    ranks = ResearchRank.objects.filter(run=run).select_related("result")
    assert {r.result.site_ref: r.group for r in ranks} == groups
    without = admin_client.get(f"/api/v1/outreach/?run={run.pk}").json()["without_drafts"]
    reasons = [row["reason"] for row in without]
    both = "another office of this employer already has drafts"
    assert reasons == ([both] if closed_on == "2026-12-28" else [])


def test_a_canteen_stays_with_one_office_and_a_dispute_is_reviewed(places, save):  # noqa: F811
    more = [fact("osm-n1", "canteen", "yes")]
    more += [
        fact("osm-n2", "closed", v, source_url=f"https://example.com/{v}") for v in ("yes", "no")
    ]
    run = two_offices(places, save, *more)
    ranks = {r.result.site_ref: r for r in ResearchRank.objects.filter(run=run)}
    assert {name: float(r.points) for name, r in ranks.items()} == {"osm-n1": 9, "osm-n2": 34}
    assert {name: r.group for name, r in ranks.items()} == {"osm-n1": "ready", "osm-n2": "review"}


def test_a_contact_of_the_group_is_one_at_every_office(places, save):  # noqa: F811
    run = two_offices(places, save, scope="group")
    assert not ResearchRank.objects.filter(run=run, persona_contact=True).exists()


@pytest.fixture
def erasable_history(transactional_db):
    """History refuses to be deleted, which the clean-up after such a test has to do."""
    yield
    with connection.cursor() as cursor:
        cursor.execute("select name, sql from sqlite_master where type = 'trigger'")
        guards = cursor.fetchall()
        for name, _ in guards:
            cursor.execute(f'drop trigger "{name}"')
        for model in (Draft.used_in.through, Draft, ResearchRank, ScoreResult, CampaignRun):
            model._base_manager.all()._raw_delete(connection.alias)
        for _, statement in guards:
            cursor.execute(statement)


def test_an_existing_database_keeps_its_runs_drafts_and_contacts(erasable_history, campaign):
    old = [("crm", "0008"), ("discovery", "0003"), ("outreach", "0003")]
    graph = MigrationExecutor(connection).loader.graph
    names = {app: [n for a, n in graph.nodes if a == app] for app, _ in old}
    before = [(app, next(n for n in names[app] if n.startswith(number))) for app, number in old]
    latest = graph.leaf_nodes()
    try:
        get = MigrationExecutor(connection).migrate(before).apps.get_model
        company = get("crm", "Company").objects.create(
            data_class="research", company_id="ahorn", name="Ahorn GmbH"
        )
        site = get("crm", "Site").objects.create(
            data_class="research", site_id="osm-n1", company=company, search_city=campaign.city
        )
        for field, value in (("public_contact", "Personalleiterin"), ("canteen", "yes")):
            get("crm", "Evidence").objects.create(
                site=site, field=field, value=value, scope="group", confidence="reported",
                source_url="https://example.com/a", checked_on=TODAY,
            )  # fmt: skip
        run = get("crm", "CampaignRun").objects.create(
            campaign_id=campaign.pk, settings=campaign.as_settings(), data_class="research"
        )
        result = get("crm", "ScoreResult").objects.create(
            run=run, site=site, site_ref="osm-n1", company_name="Ahorn GmbH", score=0,
            eligibility="review", qualified=False, rank=1, eligibility_reasons=[], factors=[],
            evidence=[], low_priority=False,
        )  # fmt: skip
        draft = get("outreach", "Draft").objects.create(
            result=result, persona="HR", channel="email", step=1, body="Text", provenance=[]
        )
        rank = get("discovery", "ResearchRank").objects.create(
            run=run, result=result, rank=1, group="ready", points=45, tied=1, as_of=TODAY,
            persona_contact=True,
        )  # fmt: skip
    finally:
        MigrationExecutor(connection).migrate(latest)
    assert list(Draft.objects.get(pk=draft.pk).used_in.values_list("pk", flat=True)) == [result.pk]
    scopes = dict(Evidence.objects.values_list("field", "scope"))
    assert scopes == {"public_contact": "company", "canteen": "group"}
    kept = ResearchRank.objects.get(pk=rank.pk)
    assert (kept.rank, float(kept.points), kept.why) == (1, 45, {})
    with pytest.raises(DatabaseError), connection.cursor() as cursor:
        cursor.execute("update discovery_researchrank set rank = 2")


@pytest.mark.parametrize(
    "city, quote, counts",
    [
        (
            "Nürnberg",
            "150 people worked at our plant in Leipzig before we moved to Nürnberg",
            False,
        ),
        ("Nürnberg", "150 Mitarbeiter an unserem Standort in Leipzig, Zentrale: Nürnberg", False),
        ("Neu-Ulm", "150 Mitarbeiter am Standort in Neu-Ulm", True),
        ("Bad Homburg", "150 Mitarbeiter am Standort in Bad Nauheim", False),
        ("Bad Homburg", "150 Mitarbeiter am Standort in Bad Homburg", True),
        ("Kassel", "150 Mitarbeiter am Standort in Hessen", True),
        ("Nürnberg", "150 people at our office at Nordring 12", True),
        ("Fürth", "150 Mitarbeiter am Hauptsitz in Fürth-Burgfarrnbach", True),
        ("Nürnberg", "Zentrale in Nürnberg. An unserem Standort in Leipzig arbeiten 150.", False),
        ("Nürnberg", "Unser Standort in Leipzig wächst. In Nürnberg arbeiten 150 Menschen.", True),
        ("Nürnberg", "An unserem Standort in Leipzig 150 Mitarbeitende", False),
        ("Nürnberg", "150 people at our office at Konrad-Zuse-Platz 8", True),
        ("Nürnberg", "150 people at our office at Karl-Grillenberger-Str. 12", True),
        ("Kassel", "150 Mitarbeiter am Standort in Mittelfranken", True),
        ("Nürnberg", "150 people at our office at Fürther Straße 212", True),
        ("Nürnberg", "Unser Standort in Leipzig wächst. Dort arbeiten 150 Menschen.", False),
        ("Nürnberg", "In Nürnberg sind wir zu Hause. Dort arbeiten 150 Menschen.", True),
        ("Nürnberg", "Hier arbeiten 150 Menschen. Mehr zum Standort in Leipzig.", True),
        ("Bad Homburg vor der Höhe", "150 Mitarbeiter am Standort in Bad Homburg", True),
    ],
)
def test_a_headcount_belongs_to_the_town_of_its_workplace(places, ranked, city, quote, counts):  # noqa: F811
    places("a", city=city)
    found, _, _ = ranked([fact("a", "site_staff", "150", excerpt=quote)])
    assert ("site headcount" not in found["a"]["missing"]) is counts


@pytest.mark.parametrize(
    "field, value", [("canteen", "yes"), ("canteen", "no"), ("attendance", "yes")]
)
def test_a_claim_about_the_company_is_none_about_this_office(employers, save, field, value):  # noqa: F811
    (site,) = employers(1)
    _, first = save([*researched(site), fact(site, field, value, scope="company")])
    second = rerank(persona="Office Manager")
    # The first run reads the file, the second one the CRM. 14 + 10 + 10.
    assert order(second) == [(site, 34)]
    assert part(first, site, "lunch_gap") == part(first, site, "attendance") == 0
    assert "documented canteen" not in ResearchRank.objects.get(run=first).points_by_part


def test_a_dispute_is_called_one_and_a_canteen_costs_what_it_costs(employers, save, admin_client):  # noqa: F811
    dispute, canteen = employers(2)
    rows = [f for s in (dispute, canteen) for f in researched(s, role="Personalleiterin")]
    for value in ("yes", "no"):
        page = f"https://example.com/{value}"
        rows.append(fact(dispute, "canteen", value, source_url=page))
        rows.append(fact(dispute, "attendance", value, source_url=page))
    save([*rows, fact(canteen, "canteen", "yes")])
    # Without a signal 30 are lost. A canteen here loses 20 twice: not earned, and taken off.
    run = rerank(persona="HR", weight_lunch_gap=20, weight_signals=30, weight_attendance=10)
    why = {r.result.site_ref: r.why for r in ResearchRank.objects.filter(run=run)}
    texts = [gap["text"] for gap in why[dispute]["gaps"]]
    assert (
        "sources disagree on a canteen here" in texts and "sources disagree on office days" in texts
    )
    assert why[canteen]["gaps"][0]["text"] == "a canteen is documented here"


def test_the_address_is_shown_with_the_page_that_confirms_it(employers, save):  # noqa: F811
    (site,) = employers(1)
    other = fact(site, "address", "Allee 99", source_url="https://example.com/0")
    save([other, *researched(site)])
    why = ResearchRank.objects.get(run=rerank(persona="HR")).why
    (address,) = [f for f in why["facts"] if f["factor"] == "delivery"]
    assert address["source"] == "https://example.com/a"


@pytest.mark.parametrize(
    "day, en, de",
    [("2027-06-30", "30 June 2027", "30.06.2027"), ("2027-06", "2027-06", "2027-06")],
)
def test_an_office_that_will_close_says_so_first(employers, save, admin_client, day, en, de):  # noqa: F811
    (site,) = employers(1)
    save([*researched(site), fact(site, "closed", "yes", event_date=day)])
    run = rerank(persona="Office Manager")
    page = f"/api/v1/leads/{run.pk}/"
    assert admin_client.get(page).json()["top"][0]["gap"] == f"this office will close: {en}"
    admin_client.get("/?lang=de")
    german = admin_client.get(page).json()["top"][0]["gap"]
    assert german == f"Dieser Standort schließt: {de}"


@pytest.mark.parametrize(
    "values, day, state",
    [
        (["yes"], date(2026, 12, 1), "exclude"),
        (["yes"], date(2027, 6, 30), "eligible"),
        (["yes", "no"], None, "review"),
    ],
)
def test_a_closed_office_is_no_lead_whatever_else_is_verified(campaign, values, day, state):
    company = Company.objects.create(data_class="research", company_id="a", name="Ahorn GmbH")
    site = Site.objects.create(
        data_class="research", site_id="a", company=company, search_city=campaign.city,
        site_staff=100, agency_listing=False,
    )  # fmt: skip
    base = {"site": site, "scope": "site", "checked_on": TODAY, "source_url": "https://example.com"}
    Evidence.objects.create(**base, field="site_staff", value="100", confidence="verified")
    for value in values:
        Evidence.objects.create(
            **base, field="closed", value=value, event_date=day, confidence="reported"
        )
    settings = campaign.as_settings()
    assert score_site(build_facts(site, settings, TODAY), settings).eligibility == state


def test_the_places_need_the_right_to_see_them(employers, save, client, django_user_model):  # noqa: F811
    first, last = employers(2)
    rows = researched(first, role="Personalleiterin")
    save([*rows, fact(last, "site_staff", "90")])
    run = rerank(persona="HR")
    user = django_user_model.objects.create_user("reader", password="x", is_staff=True)
    page = f"/api/v1/outreach/?run={run.pk}"

    def shown():
        client.force_login(django_user_model.objects.get(pk=user.pk))
        answer = client.get(page).json()
        return [s["rank"] for s in answer["sequences"]], len(answer["without_drafts"])

    def allow(*names):
        user.user_permissions.add(*Permission.objects.filter(codename__in=names))

    allow("view_draft")
    assert shown() == ([None], 0)
    allow("view_scoreresult", "view_researchrank", "view_campaignrun")
    assert shown() == ([1], 1)


def test_a_narrower_list_claims_nothing_about_the_others(employers, save, admin_client):  # noqa: F811
    first, last = employers(2)
    save([f for s in (first, last) for f in researched(s, role="Personalleiterin")])
    run = rerank(persona="HR")
    site = Site.objects.get(site_id=first)
    answer = admin_client.get(f"/api/v1/outreach/?run={run.pk}&employer={site.pk}").json()
    assert answer["total"] == 1 and answer["without_drafts"] == []


@pytest.mark.parametrize(
    "days, reported, group, eligibility",
    [
        (["2027-06"], "2026-12-01", "ready", "review"),
        (["2027-06-30", "2027-09-30"], "", "ready", "review"),
        (["2026-12"], "", "ready", "review"),  # Any day of this month.
        (["2026-11"], "2026-12-01", "rejected", "exclude"),
    ],
)
def test_a_closing_day_reads_the_same_from_the_file_and_the_crm(
    employers,  # noqa: F811
    save,  # noqa: F811
    days,
    reported,
    group,
    eligibility,
):
    (site,) = employers(1)
    save(researched(site))
    closing = [fact(site, "closed", "yes", event_date=d, reported_on=reported) for d in days]
    _, first = save([*researched(site), *closing])
    for run in (first, rerank(persona="Office Manager")):
        assert ResearchRank.objects.get(run=run).group == group
        assert run.results.get().eligibility == eligibility


def test_a_closing_day_that_nobody_can_read_is_reviewed(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(researched(site))
    Evidence.objects.create(
        site=Site.objects.get(), field="closed", value="yes", scope="site", checked_on=TODAY,
        source_url="https://example.com/a", confidence="reported", date_as_published="Ende 2027",
    )  # fmt: skip
    run = rerank(persona="Office Manager")
    assert ResearchRank.objects.get(run=run).group == "review"
    assert run.results.get().eligibility == "review"


def test_the_coming_closure_stands_before_every_other_gap(employers, save):  # noqa: F811
    (site,) = employers(1)
    more = [fact(site, "canteen", "yes"), fact(site, "closed", "yes", event_date="2027-06-30")]
    save([*researched(site), *more])
    run = rerank(weight_lunch_gap=60, weight_local_size=5, weight_attendance=5, weight_signals=10)
    gaps = ResearchRank.objects.get(run=run).why["gaps"]
    assert gaps[0]["text"] == "this office will close: {day}"


def test_a_person_known_at_both_offices_counts_at_both(places, save):  # noqa: F811
    for number in (1, 2):
        item = places(f"osm-n{number}", address=f"Testweg {number}")
        item.name = "Ahorn GmbH"
        item.save()
    rows = [f for n in (1, 2) for f in researched(f"osm-n{n}", role="Personalleiterin")]
    rows[-1]["source_url"] = "https://example.com/b"
    save(rows)
    run = rerank(persona="HR")
    assert ResearchRank.objects.filter(run=run, persona_contact=True).count() == 2


def test_nobody_inherits_the_office_of_an_erased_person(places, save):  # noqa: F811
    for number in (1, 2):
        item = places(f"osm-n{number}", address=f"Testweg {number}")
        item.name = "Ahorn GmbH"
        item.save()
    rows = [f for n in (1, 2) for f in researched(f"osm-n{n}", role="Personalleiterin")]
    rows[-1] |= {"source_url": "https://example.com/b", "person": "Rita Rechner"}
    save(rows)
    assert ResearchRank.objects.filter(run=rerank(persona="HR"), persona_contact=True).count() == 2
    Contact.objects.get(name="Rita Rechner").delete()
    left = ResearchRank.objects.get(run=rerank(), persona_contact=True)
    assert left.result.site_ref == "osm-n1"


def test_an_impossible_closing_month_cannot_be_read():
    assert closing_day("2027-13") is None and closing_day("2027-06; 2027-09-30") == "2027-06"


@pytest.mark.parametrize(
    "quote, counts",
    [
        ("150 people at the Leipzig site, 20 at the Nürnberg site.", False),
        ("20 people at the Nürnberg site, 150 at the Leipzig site.", False),
        ("20 people at the Leipzig site, 150 at the Nürnberg site.", True),
        ("150 people at the Nürnberg site, 20 at the Leipzig site.", True),
        ("Am Standort in Nürnberg arbeiten 20 Personen, am Standort in Leipzig 150.", False),
        ("Am Standort in Nürnberg arbeiten 150 Personen, am Standort in Leipzig 20.", True),
        ("In Zirndorf arbeiten 150 und in Nürnberg 20 Menschen.", False),
        ("In Zirndorf arbeiten 20 und in Nürnberg 150 Menschen.", True),
        ("In Leipzig und Nürnberg arbeiten 150 Menschen.", False),
        ("In Zirndorf und Nürnberg arbeiten 150 Menschen.", False),
        ("In Nürnberg, Fürth und Erlangen arbeiten 150 Menschen.", False),
        ("In Leipzig und Nürnberg arbeiten 150 bzw. 20 Menschen.", False),
        ("In Leipzig arbeiten 150 Menschen.", False),
        ("Standorte in Leipzig und am Standort in Nürnberg. Insgesamt 150 Menschen.", False),
        ("Weltweit 150 Mitarbeitende, davon 20 in Nürnberg.", False),
        ("150 Mitarbeitende am Standort in Nürnberg; weitere Büros in Leipzig und Berlin.", True),
        ("150 Mitarbeitende, gegründet 1908 in Nürnberg.", True),
        ("150 Mitarbeitende, Testweg 12, 90411 Nürnberg.", True),
        ("100 bis 150 Mitarbeitende in Nürnberg, 20 in Leipzig.", True),
        ("150 people at Berliner Straße 5.", True),
        ("In Nürnberg arbeiten 150 Menschen in Voll- und Teilzeit.", True),
        ("At our Nuremberg office, 150 employees work in Research and Development.", True),
        ("Am Standort Nürnberg arbeiten 150 Beschäftigte in Montage und Lager.", True),
        ("150 Mitarbeitende an sieben Standorten, Zentrale in Nürnberg.", False),
        ("150 Mitarbeitende in Deutschland, Hauptsitz Nürnberg.", False),
        ("We have 150 employees across Germany, based in Nuremberg.", False),
        ("Neuer Firmensitz: die 150 Beschäftigten an drei Standorten werden hier vereint.", True),
        ("Das Unternehmen mit Sitz in Nürnberg beschäftigt weltweit 150 Mitarbeitende.", False),
        ("Die Firma mit Sitz in Nürnberg beschäftigt 150 Mitarbeiter an 5 Standorten.", False),
        ("150 people work at our three locations around Nuremberg.", False),
        ("Am Standort Nürnberg arbeiten 150 Menschen in Produktion und Verwaltung.", True),
        ("Standort: Nürnberg, Mitarbeiter: 150", True),
        ("150 Mitarbeiter in Produktion und Verwaltung am Standort Nürnberg", True),
        ("In Nürnberg arbeiten 150 Menschen in Teilzeit und Vollzeit.", True),
        ("Am Leipziger Standort arbeiten 150 Mitarbeitende.", False),
        ("Im Berliner Büro sitzen 150 Mitarbeitende.", False),
        ("Am Nürnberger Standort arbeiten 150 Menschen, am Leipziger Standort 20.", True),
        ("Am Standort Nürnberg arbeiten 150 Menschen auf 5.000 m².", True),
        ("In Nürnberg arbeiten 150 Menschen aus 20 Nationen.", True),
        ("In Nürnberg arbeiten zwischen 100 und 150 Menschen.", True),
        ("Am Standort Teststraße 1 in Nürnberg arbeiten 150 Beschäftigte.", True),
        ("In Zirndorf arbeiten 150 Menschen.", False),
        ("150 people at the Zirndorf site.", False),
        ("An den Standorten Nürnberg und Leipzig arbeiten 150 Menschen.", False),
        ("150 Mitarbeitende an den Standorten Nürnberg und Leipzig.", False),
        ("We employ 150 people in our Leipzig and Nuremberg offices.", False),
        ("We employ 150 people in our Nuremberg and Leipzig offices.", False),
        ("Die 150 Kollegen verteilen sich auf Nürnberg und Fürth.", False),
        ("150 employees across Nuremberg, Berlin and Hamburg", False),
        ("Insgesamt 150 Mitarbeitende. In Nürnberg sind es 20.", False),
        ("In Nürnberg arbeiten 20 Menschen. Insgesamt sind es 150.", False),
        ("150 employees worldwide, headquartered in Nuremberg.", False),
        ("Insgesamt arbeiten in Nürnberg 150 Menschen.", True),
        ("Insgesamt arbeiten hier 150 Menschen.", True),
        ("Unser Werk bei Leipzig beschäftigt 150 Menschen.", False),
        ("Our plant near Leipzig employs 150 people.", False),
        ("Am Standort in Leipzig arbeiten 150 Menschen. Seit 150 Jahren in Nürnberg.", False),
        ("Am Standort in Leipzig arbeiten 150. In Nürnberg arbeiten 2.150 Menschen.", False),
        ("Am Standort Leipzig arbeiten 150 Beschäftigte.", False),
        ("Am Standort Zirndorf arbeiten 150 Beschäftigte.", False),
        ("150 people at the Leipzig site.", False),
        ("Am Standort Nürnberg arbeiten 150 Beschäftigte.", True),
        ("In Nürnberg arbeiten 20 unserer 150 Mitarbeitenden.", False),
        ("20 of our 150 employees work in Nuremberg.", False),
        ("Nürnberg: 20 Mitarbeitende | Leipzig: 150 Mitarbeitende", False),
        ("Nürnberg: 150 Mitarbeitende | Leipzig: 20 Mitarbeitende", True),
        ("Insgesamt 150 Mitarbeitende. Davon arbeiten 20 in Nürnberg.", False),
        ("In Leipzig haben wir ein großes Werk. Dort arbeiten 150 Menschen.", False),
        ("In Zirndorf arbeiten 150 Menschen, der Vertrieb sitzt in Nürnberg.", False),
        ("In Nürnberg arbeiten zwanzig Menschen, in Zirndorf 150.", False),
        ("Nürnberg: Administration 20, Zirndorf: Produktion 150.", False),
        ("In Leipzig arbeiten 150 Menschen, am Standort in Nürnberg ebenfalls 150.", True),
        ("Am Standort in Nürnberg arbeiten 150 Menschen, in Leipzig ebenfalls 150.", True),
        ("150 Mitarbeitende am Standort in Nürnberg, weitere Büros in Leipzig.", True),
        ("We have 150 employees at our site in Nuremberg and offices in Berlin.", True),
        ("150 people work in Nuremberg and at our site in Leipzig.", False),
        ("Wir sind 150 Mitarbeitende und seit 25 Jahren in Nürnberg.", True),
        ("Unsere 150 Mitarbeitenden betreuen Kunden in Berlin.", True),
        ("150 people work here. Our clients are in Berlin.", True),
    ],
)
def test_a_figure_belongs_to_the_town_it_is_said_of(places, ranked, quote, counts):  # noqa: F811
    places("a")
    found, _, _ = ranked([fact("a", "site_staff", "150", excerpt=quote)])
    assert ("site headcount" not in found["a"]["missing"]) is counts
    assert ("another place" in found["a"]["facts_not_used"]) is not counts


def one_page_for_two(places, *people):  # noqa: F811
    """One company with two offices, and one named HR manager for each, all from one page."""
    for number in (1, 2):
        item = places(f"osm-n{number}", address=f"Testweg {number}")
        item.name = "Ahorn GmbH"
        item.save()
    rows = [f for n in (1, 2) for f in researched(f"osm-n{n}", role="Personalleiterin")]
    contacts = [row for row in rows if row["field"] == "contact"]
    for row, person in zip(contacts, people, strict=True):
        row["person"] = person
    return rows


def with_contact(run) -> list[str]:
    ranks = ResearchRank.objects.filter(run=run, persona_contact=True)
    return sorted(ranks.values_list("result__site_ref", flat=True))


@pytest.mark.parametrize("erased, left", [("Rita Rechner", "osm-n1"), ("Erika Beispiel", "osm-n2")])
def test_an_erasure_gives_nobody_the_office_of_the_erased(places, save, erased, left):  # noqa: F811
    rows = one_page_for_two(places, "Erika Beispiel", "Rita Rechner")
    save(rows)
    before = rerank(persona="HR")
    kept = list(ResearchRank.objects.filter(run=before).values())
    Contact.objects.get(name=erased).delete()
    assert with_contact(rerank(persona="HR")) == [left]
    save(rows)  # The same file again brings neither the person nor the office back.
    assert with_contact(rerank(persona="HR")) == [left]
    assert list(ResearchRank.objects.filter(run=before).values()) == kept


def test_somebody_named_for_both_offices_keeps_both_after_an_erasure(places, save):  # noqa: F811
    rows = one_page_for_two(places, "Erika Beispiel", "Erika Beispiel")
    contact = next(row for row in rows if row["field"] == "contact")
    save([*rows, {**contact, "person": "Rita Rechner"}])
    Contact.objects.get(name="Rita Rechner").delete()
    assert with_contact(rerank(persona="HR")) == ["osm-n1", "osm-n2"]


def test_contacts_from_before_the_link_are_not_guessed_after_an_erasure(places, save):  # noqa: F811
    save(one_page_for_two(places, "Erika Beispiel", "Rita Rechner"))
    for contact in Contact.objects.all():
        contact.named_in.clear()  # As in a database from before.
    assert with_contact(rerank(persona="HR")) == ["osm-n1", "osm-n2"]
    Contact.objects.get(name="Rita Rechner").delete()
    assert with_contact(rerank(persona="HR")) == []


@pytest.mark.parametrize(
    "day, group, official",
    [
        ("2027-02-31", "review", True),
        ("2027-02-29", "review", True),  # No leap year.
        ("2028-02-29", "ready", False),
        ("2027-02", "ready", False),
        ("2027-06-30; 2027-02-31", "review", True),
    ],
)
def test_an_impossible_closing_day_is_reviewed_in_both_results(
    employers,  # noqa: F811
    save,  # noqa: F811
    campaign,
    day,
    group,
    official,
):
    (site,) = employers(1)
    save(researched(site))
    office = Site.objects.get()
    Evidence.objects.create(
        site=office, field="closed", value="yes", scope="site", checked_on=TODAY,
        source_url="https://example.com/a", confidence="reported", date_as_published=day,
    )  # fmt: skip
    run = rerank(persona="Office Manager")
    assert ResearchRank.objects.get(run=run).group == group
    # "review" alone would also be the answer for an office that nobody has verified yet.
    assert ("closed" in build_facts(office, campaign.as_settings(), TODAY).conflicts) is official


@pytest.mark.parametrize("day, readable", [("2027-02-31", False), ("2028-02-29", True)])
def test_a_file_with_an_impossible_closing_day_is_refused(employers, save, day, readable):  # noqa: F811
    (site,) = employers(1)
    rows = [*researched(site), fact(site, "closed", "yes", event_date=day)]
    if readable:
        _, run = save(rows)
        assert [ResearchRank.objects.get(run=r).group for r in (run, rerank())] == ["ready"] * 2
    else:
        with pytest.raises(CommandError, match="unreadable date"):
            save(rows)
        assert not Evidence.objects.exists()


def unlink(places, save, *rows):  # noqa: F811
    """Two people of one company as an earlier database holds them, one of them erased later."""
    save([*one_page_for_two(places, "Erika Beispiel", "Rita Rechner"), *rows])
    for contact in Contact.objects.all():
        contact.named_in.clear()
    Contact.objects.get(name="Rita Rechner").delete()


def test_an_old_contact_of_the_group_does_not_become_that_of_an_office(places, save):  # noqa: F811
    unlink(places, save)
    Evidence.objects.filter(field="public_contact", site__site_id="osm-n1").update(scope="group")
    assert with_contact(rerank(persona="HR")) == []


def test_deleting_the_evidence_of_a_contact_gives_them_no_other_office(places, save):  # noqa: F811
    save(one_page_for_two(places, "Erika Beispiel", "Rita Rechner"))
    Contact.objects.get(name="Rita Rechner").delete()
    Evidence.objects.get(field="public_contact", site__site_id="osm-n1").delete()
    assert with_contact(rerank(persona="HR")) == []


def test_a_file_about_one_office_takes_nobody_from_the_other(places, save):  # noqa: F811
    rows = one_page_for_two(places, "Erika Beispiel", "Erika Beispiel")
    save(rows)
    Contact.objects.get().named_in.clear()  # As in a database from before.
    save([row for row in rows if row["site_id"] == "osm-n1"])
    assert with_contact(rerank(persona="HR")) == ["osm-n1", "osm-n2"]


def test_a_person_named_for_the_office_keeps_it_beside_a_wider_page(employers, save):  # noqa: F811
    (site,) = employers(1)
    rows = researched(site, role="Personalleiterin")
    wider = {**rows[-1], "scope": "group", "source_url": "https://example.com/b"}
    save([*rows, wider])
    assert with_contact(rerank(persona="HR")) == [site]


@pytest.mark.parametrize(
    "region, city, text",
    [
        ("Hessen", "Frankfurt am Main", "Am Standort Essen arbeiten 150 Beschäftigte."),
        ("Köln-Regbez", "Leverkusen", "In Köln arbeiten 150 Menschen."),
        ("Berlin", "Potsdam", "In Berlin arbeiten 150 Menschen."),
    ],
)
def test_a_town_inside_the_name_of_the_region_is_still_a_town(region, city, text):
    figure = re.compile(r"\b150\b")
    assert "another place" in (_said_of_another(text, figure, city, region) or "")


def test_the_region_itself_is_no_other_town():
    text = "In Nürnberg in Mittelfranken arbeiten 150 Menschen."
    assert _said_of_another(text, re.compile(r"\b150\b"), "Nürnberg", "Mittelfranken") == ""
