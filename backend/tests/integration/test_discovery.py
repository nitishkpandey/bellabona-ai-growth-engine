"""City-driven discovery from a small hand-written OSM file. Expected values are by hand."""

import json
from collections import Counter
from xml.sax.saxutils import quoteattr

import pytest

from crm.models import Company, Evidence, Site
from discovery.models import Candidate
from engines.lead_engine.discovery import choose_sample, discover, promote_sample
from engines.lead_engine.verification import run_campaign

CENTRE = (49.45, 11.08)


@pytest.fixture
def extract(tmp_path):
    """Write nodes given as (id, lat offset, tags) and the source record beside the file."""

    def write(*rows, region="mittelfranken", city="Nürnberg", name="test"):
        path = tmp_path / f"{name}.osm"
        nodes = [(1, 0, {"place": "city", "name": city}), *rows]
        body = "".join(
            f'<node id="{i}" version="1" lat="{CENTRE[0] + offset}" lon="{CENTRE[1]}">'
            + "".join(f"<tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in tags.items())
            + "</node>"
            for i, offset, tags in nodes
        )
        path.write_text(f'<osm version="0.6">{body}</osm>', encoding="utf-8")
        source = {
            "provider": "Test fixture",
            "region": region,
            "url": "https://example.com/x",
            "licence": "ODbL 1.0",
            "attribution": "© OpenStreetMap contributors",
            "data_date": "2026-12-26",
            "retrieved_at": "2026-12-27",
            "acquisition": "fixture",
        }
        path.with_name(path.name + ".source.json").write_text(json.dumps(source))
        return path

    return write


def office(name, street="Teststraße", number="1", city="Nürnberg", kind="company", **tags):
    values = {
        "office": kind,
        "name": name,
        "addr:street": street,
        "addr:housenumber": number,
        "addr:city": city,
    }
    return {k: v for k, v in {**values, **tags}.items() if v}


@pytest.fixture
def mixed(extract):
    return extract(
        (10, 0.010, office("Alpha GmbH", website="alpha.example")),
        (11, 0.0101, office("ALPHA", street="Teststr.")),  # Same place, legal form missing.
        (12, 0.050, office("Alpha GmbH", street="Ringweg", number="9")),  # A real second branch.
        (13, 0.020, office("Zeit Personal", number="3", kind="employment_agency")),
        (14, 0.021, office("Rathaus", number="4", kind="government")),
        (15, 0.900, office("Fern AG", number="5")),
        (16, 0.100, office("Nachbar AG", number="6", city="Fürth")),
        (17, 0.030, office("Ohne Adresse AG", street="", city="")),
        (18, 0.040, office("Beta Software GmbH", number="7", kind="it")),
        (19, 0.0401, office("Beta Softwares GmbH", number="7", kind="it")),  # Uncertain match.
        (20, 0.041, {"office": "company"}),  # No name.
    )


def statuses():
    return {c.candidate_id: c.status for c in Candidate.objects.all()}


def test_every_raw_row_gets_exactly_one_status(campaign, mixed):
    run = discover(campaign, mixed)
    assert statuses() == {
        "osm-n10": "employer",
        "osm-n11": "duplicate",
        "osm-n12": "employer",
        "osm-n13": "agency",
        "osm-n14": "non_target",
        "osm-n15": "outside_area",
        "osm-n16": "nearby_city",
        "osm-n17": "unresolved",
        "osm-n18": "employer",
        "osm-n19": "match_review",
    }
    assert run.counts["raw_rows"] == 11
    assert run.counts["unnamed"] == 1
    assert sum(run.counts["by_status"].values()) + run.counts["unnamed"] == run.counts["raw_rows"]
    assert (run.counts["distinct_sites"], run.counts["distinct_employers"]) == (3, 2)
    assert Candidate.objects.get(candidate_id="osm-n11").match_of == "osm-n10"
    assert Candidate.objects.get(candidate_id="osm-n19").match_of == "osm-n18"


def test_rerun_reuses_identifiers(campaign, mixed):
    discover(campaign, mixed)
    before = dict(Candidate.objects.values_list("candidate_id", "pk"))
    discover(campaign, mixed)
    assert dict(Candidate.objects.values_list("candidate_id", "pk")) == before


def test_different_legal_forms_at_different_places_stay_separate(campaign, extract):
    run = discover(
        campaign,
        extract((10, 0.01, office("Meier GmbH")), (11, 0.05, office("Meier AG", street="Ringweg"))),
    )
    assert run.counts["distinct_employers"] == 2


def test_known_research_site_is_not_newly_discovered(research, extract):
    run = discover(
        research,
        extract((10, 0.01, office("DATEV", street="Paumgartnerstraße", number="6-14"))),
    )
    assert statuses() == {"osm-n10": "known"}
    assert run.counts["distinct_sites"] == 0


@pytest.mark.parametrize(
    "change",
    [{"region": "Oberbayern"}, {"city": "Stuttgart"}, {"city": "Stuttgart", "region": "X"}],
)
def test_uncovered_place_warns_and_returns_no_stale_rows(change, campaign, mixed):
    discover(campaign, mixed)
    for name, value in change.items():
        setattr(campaign, name, value)
    campaign.save()
    run = discover(campaign, mixed)
    assert run.coverage_warning
    assert run.candidates.count() == 0
    assert choose_sample(run, size=20, seed=1) == []


def test_another_city_in_the_same_extract_needs_no_code_change(campaign, extract):
    path = extract(
        (10, 0.01, office("Alpha GmbH", city="Erlangen")),
        (11, 0.02, office("Beta GmbH", number="2")),
        city="Erlangen",
    )
    campaign.city = "Erlangen"
    campaign.save()
    discover(campaign, path)
    assert statuses() == {"osm-n10": "employer", "osm-n11": "nearby_city"}


def test_radius_comes_from_the_campaign(campaign, extract):
    path = extract((10, 0.09, office("Alpha GmbH")))  # About 10 km north.
    campaign.radius_km = 9
    campaign.save()
    discover(campaign, path)
    assert statuses() == {"osm-n10": "outside_area"}
    campaign.radius_km = 11
    campaign.save()
    discover(campaign, path)
    assert statuses() == {"osm-n10": "employer"}


def test_removed_source_row_is_not_current_any_more(campaign, extract):
    discover(campaign, extract((10, 0.01, office("A GmbH")), (11, 0.02, office("B", number="2"))))
    run = discover(campaign, extract((10, 0.01, office("A GmbH")), name="later"))
    assert [c.candidate_id for c in run.candidates.all()] == ["osm-n10"]


def test_sample_is_reproducible_and_one_site_per_employer(campaign, extract):
    rows = [(i, i / 1000, office(f"Firma{i} GmbH", number=str(i))) for i in range(10, 40)]
    rows.append((40, 0.2, office("Firma10 GmbH", street="Ringweg")))
    path = extract(*rows)
    first = choose_sample(discover(campaign, path), size=20, seed=7)
    assert first == choose_sample(discover(campaign, path), size=20, seed=7)
    assert len(first) == len(set(first)) == 20
    run = discover(campaign, path)
    assert set(first) != set(choose_sample(run, size=20, seed=8))
    assert run.sample["population"] == 30
    assert run.sample["seed"] == 8


def test_small_population_reports_the_shortfall(campaign, mixed):
    run = discover(campaign, mixed)
    assert len(choose_sample(run, size=20, seed=1)) == 2
    assert run.sample["shortfall"] == 18


def test_promotion_is_repeatable_and_earns_no_points(campaign, mixed):
    for _ in range(2):
        run = discover(campaign, mixed)
        choose_sample(run, size=20, seed=1)
        promote_sample(run)
    assert Counter(Site.objects.values_list("data_class", flat=True)) == {"research": 2}
    assert Company.objects.count() == 2
    assert Evidence.objects.filter(field="listed_address").count() == 2
    assert Evidence.objects.filter(confidence="verified").count() == 0
    site = Site.objects.get(site_id="osm-n18")
    assert (site.site_staff, site.canteen, site.delivery_confirmed) == (None, "unknown", None)
    assert site.company.industry == "technology"
    results = run_campaign(campaign, "research").results
    assert {(r.eligibility, float(r.score), r.qualified) for r in results.all()} == {
        ("review", 0.0, False)
    }


def test_promotion_never_overwrites_a_reviewer(campaign, mixed):
    run = discover(campaign, mixed)
    choose_sample(run, size=20, seed=1)
    promote_sample(run)
    Site.objects.filter(site_id="osm-n18").update(site_staff=80, canteen="no")
    promote_sample(run)
    site = Site.objects.get(site_id="osm-n18")
    assert (site.site_staff, site.canteen) == (80, "no")


def test_command_reports_counts_and_missing_source(campaign, mixed, run_command, tmp_path):
    from django.core.management import CommandError

    out = run_command("discover", file=str(mixed), seed=3)
    assert "distinct local sites: 3" in out
    assert "OpenStreetMap contributors" in out
    assert "seed 3" in out
    with pytest.raises(CommandError, match="source record"):
        run_command("discover", file=str(tmp_path / "missing.osm"))
