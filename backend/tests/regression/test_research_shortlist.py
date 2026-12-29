"""The research shortlist, with invented employers and points added up by hand."""

import csv
import json
from datetime import date

import pytest
from django.core.management import CommandError
from django.utils import timezone

from crm.models import Contact, Evidence, Site
from discovery.models import Candidate, DiscoveryRun

VACANCY, MOVE = "office_or_hr_vacancy", "office_opening_or_move"
TODAY = "2026-12-27"
HEAD = ["site_id", "field", "value", "scope", "source_url", "excerpt", "event_date"]
HEAD += ["reported_on", "checked_on", "method", "person"]


@pytest.fixture
def places(campaign):
    run = DiscoveryRun.objects.create(
        campaign=campaign, city=campaign.city, region=campaign.region, radius_km=25, source={}
    )

    def add(name, **values):
        defaults = {
            "industry": "technology",
            "office_type": "test",
            "address": "Testweg 1",
            "city": campaign.city,
            "distance_km": 3.0,
            "status": "employer",
        }
        return Candidate.objects.create(
            candidate_id=name, run=run, name=f"{name} GmbH", **{**defaults, **values}
        )

    return add


def fact(site, field, value, **values):
    return {
        "site_id": site,
        "field": field,
        "value": value,
        "scope": "site",
        "source_url": "https://example.com/a",
        "excerpt": "Beispieltext",
        "event_date": "",
        "checked_on": TODAY,
        "method": "manual",
        **values,
    }


def complete(site, staff="80", role="Office Manager"):
    """40 points at most: headcount 14 or 20, address 10 and an office contact 10, if the campaign
    writes to office managers."""
    return [
        fact(site, "site_staff", staff),
        fact(site, "address", "Testweg 1"),
        fact(site, "contact", role, person="Erika Beispiel"),
    ]


@pytest.fixture
def rank(run_command, tmp_path, settings):
    settings.VAR_DIR = tmp_path / "var"
    settings.VAR_DIR.mkdir()
    used = iter(range(99))

    def call(facts, **options):
        path = tmp_path / "facts.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEAD)
            writer.writeheader()
            writer.writerows(facts)
        folder = f"r{next(used)}"
        run_command("rank_research", str(path), folder=folder, as_of=date(2026, 12, 27), **options)
        out = settings.VAR_DIR / folder
        with (out / "research_ranking.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = {r["site_id"]: r for r in csv.DictReader(handle)}
        return rows, json.loads((out / "summary.json").read_text()), out

    return call


def test_order_points_and_reasons(places, rank):
    for name in ("a", "b", "c", "d"):
        places(name)
    facts = [
        *complete("a"),
        *complete("b"),
        fact("b", "signal", VACANCY, method="automatic"),
        *complete("c", role="Personalleiterin"),
        fact("c", "site_staff", "80", event_date="2026-04-01", source_url="https://example.com/b"),
        fact("d", "site_staff", "300"),
    ]
    rows, report, _ = rank(facts)
    # The weights of the campaign: size 20, buyer 10, signals 20, delivery 10. It writes to office
    # managers. a: 20*0.7 + 10 + 10 = 34. b: 34 + 20/2 = 44. c: 20 + 10*0.2 + 10 = 32.
    # d: 14, incomplete.
    assert [(k, float(r["research_points"]), r["group"]) for k, r in rows.items()] == [
        ("b", 44, "ready"),
        ("a", 34, "ready"),
        ("c", 32, "ready"),
        ("d", 14, "incomplete"),
    ]
    assert rows["d"]["missing"].startswith("address on a source page; named HR")
    assert [t["company"] for t in report["top"]] == ["b GmbH", "a GmbH", "c GmbH"]
    assert "current signal: office_or_hr_vacancy" in report["top"][0]["reasons"]
    assert report["current_signals_automatic"] == {VACANCY: 1}
    assert (report["official_fit_eligible"], report["official_qualified_leads"]) == (0, 0)


def test_equal_points_keep_a_stable_order(places, rank):
    for name in ("z", "m", "a"):
        places(name)
    facts = [f for name in ("m", "z", "a") for f in complete(name)]
    first, _, one = rank(facts)
    second, _, two = rank(list(reversed(facts)))
    assert list(first) == list(second) == ["a", "m", "z"]
    for name in ("research_ranking.csv", "ready.csv", "summary.json"):
        assert (one / name).read_bytes() == (two / name).read_bytes()


@pytest.mark.parametrize(
    ("staff", "group"),
    [(["49"], "rejected"), (["50"], "ready"), (["40-60"], "review"), (["43", "100"], "review")]
    + [(["50-200"], "ready"), ([], "incomplete")],
)
def test_the_campaign_minimum(places, rank, staff, group):
    places("a")
    facts = [f for f in complete("a") if f["field"] != "site_staff"]
    facts += [
        fact("a", "site_staff", value, source_url=f"https://example.com/{value}") for value in staff
    ]
    rows, _, _ = rank(facts)
    assert rows["a"]["group"] == group


def test_wider_figures_stay_separate_and_never_prove_a_site(places, rank):
    places("a")
    facts = [f for f in complete("a") if f["field"] != "site_staff"]
    rows, _, _ = rank([*facts, fact("a", "site_staff", "3000", scope="group")])
    row = rows["a"]
    assert (row["group"], row["staff"], row["wider_staff"]) == (
        "incomplete",
        "unknown",
        "3000 (group)",
    )


def test_exactly_the_minimum_needs_a_figure_for_this_site(places, rank):
    places("a")
    facts = [f for f in complete("a") if f["field"] != "site_staff"]
    rows, _, _ = rank([*facts, fact("a", "site_staff", "50", scope="company")])
    assert rows["a"]["group"] == "review"


def test_exclusions_keep_their_reason(places, rank):
    places("far", distance_km=25.1)
    places("edge", distance_km=25.0)
    places("shop", industry="retail")
    places("lost", distance_km=None, city="Anderswo")
    places("home", distance_km=None)
    places("agency", status="agency")
    names = ("far", "edge", "shop", "lost", "home", "agency")
    rows, report, out = rank([f for name in names for f in complete(name)], rejections=2)
    groups = {name: rows[name]["group"] for name in names}
    assert groups == {
        "far": "rejected",
        "edge": "ready",
        "shop": "rejected",
        "lost": "review",
        "home": "ready",
        "agency": "rejected",
    }
    assert "25.1 km is outside the 25 km radius" in rows["far"]["problems"]
    assert "retail" in rows["shop"]["problems"]
    assert "not resolved" in rows["lost"]["problems"]
    assert len(report["rejections"]) == 2
    assert (out / "rejected.csv").read_text(encoding="utf-8-sig").count("GmbH") == 3


def test_unknown_canteen_is_not_a_lunch_gap(places, rank):
    for name in ("unknown", "none", "has"):
        places(name)
    facts = [f for name in ("unknown", "none", "has") for f in complete(name)]
    facts += [fact("none", "canteen", "no"), fact("has", "canteen", "yes")]
    rows, report, _ = rank(facts)
    # 34 each, then +25 for the documented gap and -25 for the canteen.
    points = {k: float(r["research_points"]) for k, r in rows.items()}
    assert points == {"none": 59, "unknown": 34, "has": 9}
    assert (rows["unknown"]["lunch_gap"], report["lunch_gap_documented"]) == ("unknown", 1)


@pytest.mark.parametrize(
    ("kind", "values", "counts"),
    [
        (MOVE, {"event_date": "2026-06-30"}, True),
        (MOVE, {"event_date": "2026-06-29"}, False),
        (MOVE, {"event_date": "2027-02-01"}, False),
        (MOVE, {}, False),
        (MOVE, {"event_date": "2026-12-01", "excerpt": "Umzug abgesagt."}, False),
        (MOVE, {"event_date": "2026-12-01", "scope": "group"}, False),
        (VACANCY, {}, True),
        (VACANCY, {"event_date": "2026-10-27"}, False),
        (VACANCY, {"event_date": "2026-09"}, False),  # 30 September is 88 days ago.
        (VACANCY, {"event_date": "2026-11"}, True),
        (MOVE, {"event_date": "2026-11"}, False),  # No exact day.
    ],
)
def test_signals_follow_the_campaign_limits(places, rank, kind, values, counts):
    places("a")
    rows, _, _ = rank([*complete("a"), fact("a", "signal", kind, **values)])
    assert (rows["a"]["signals"], bool(rows["a"]["signals_not_current"])) == (
        kind if counts else "",
        not counts,
    )


@pytest.mark.parametrize("role", ["Recruiter", "Geschäftsführer", "Vertriebsleiter"])
def test_other_roles_do_not_make_a_row_ready(places, rank, role):
    places("a")
    rows, _, _ = rank(complete("a", role=role))
    assert (rows["a"]["group"], rows["a"]["buyer_authority"]) == ("incomplete", "none")


def test_campaign_changes_apply_without_code_changes(places, rank, campaign):
    places("small")
    places("large")
    facts = [*complete("small", "80"), *complete("large", "250")]
    campaign.min_employees_at_site = 200
    campaign.save()
    rows, _, _ = rank(facts)
    assert (rows["small"]["group"], rows["large"]["group"]) == ("rejected", "ready")


def test_nothing_in_the_crm_changes(places, rank, make_site):
    places("a")
    make_site("not-a-candidate")
    rank(complete("a"))
    assert (Site.objects.count(), Evidence.objects.count(), Contact.objects.count()) == (1, 0, 0)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"site_id": "nobody"}, "unknown site_id"),
        ({"field": "gossip"}, "field is not"),
        ({"scope": "planet"}, "scope is not"),
        ({"excerpt": ""}, "excerpt"),
        ({"source_url": "javascript:alert(1)"}, "web address"),
        ({"value": "viele"}, "site_staff must"),
        ({"value": "90-20"}, "site_staff must"),
        ({"checked_on": "gestern"}, "Row 1"),
        ({"checked_on": "2026-12"}, "checked_on"),
        ({"event_date": "2026-13"}, "Row 1"),
    ],
)
def test_unusable_facts_stop_the_run(places, rank, change, message, settings):
    places("a")
    with pytest.raises(CommandError, match=message):
        rank([fact("a", "site_staff", "80") | change])
    assert list(settings.VAR_DIR.iterdir()) == []


def test_the_default_day_is_today(places, run_command, tmp_path, settings):
    settings.VAR_DIR = tmp_path
    places("a")
    path = tmp_path / "facts.csv"
    today = str(timezone.localdate())
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEAD)
        writer.writeheader()
        writer.writerow(fact("a", "signal", MOVE, event_date=today, checked_on=today))
    run_command("rank_research", str(path), folder="out")
    text = (tmp_path / "out" / "research_ranking.csv").read_text(encoding="utf-8-sig")
    assert f"current signal: {MOVE}, {today}" in text
