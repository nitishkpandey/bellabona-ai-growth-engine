"""Independent regression cases. Run beside test_saved_order.py in backend/tests/integration/."""

from crm.models import Contact, Evidence, Site
from discovery.models import ResearchRank
from tests.integration.test_saved_order import (  # noqa: F401
    TODAY,
    employers,
    fact,
    one_day,
    places,
    private_folder,
    ranked,
    rerank,
    researched,
    save,
)


def test_independent_invalid_day(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(researched(site))
    Evidence.objects.create(
        site=Site.objects.get(),
        field="closed",
        value="yes",
        scope="site",
        checked_on=TODAY,
        source_url="https://example.com/a",
        confidence="reported",
        date_as_published="2027-02-31",
    )
    run = rerank(persona="HR")
    assert run.results.get().eligibility == "review"
    assert ResearchRank.objects.get(run=run).group == "review"


def test_independent_two_figures_two_cities(ranked, places):  # noqa: F811
    places("a")
    found, _, _ = ranked(
        [
            fact(
                "a",
                "site_staff",
                "150",
                excerpt="Am Standort in Leipzig arbeiten 150 Personen, am Standort in Nürnberg arbeiten 20 Personen.",  # noqa: E501
            )
        ]
    )
    assert "site headcount" in found["a"]["missing"]


def test_independent_erased_same_source(places, save):  # noqa: F811
    for n in (1, 2):
        item = places(f"osm-n{n}", address=f"Testweg {n}")
        item.name = "Ahorn GmbH"
        item.save()
    rows = [f for n in (1, 2) for f in researched(f"osm-n{n}", role="Personalleiterin")]
    rows[-1]["person"] = "Rita Rechner"
    save(rows)
    Contact.objects.get(name="Rita Rechner").delete()
    matches = list(
        ResearchRank.objects.filter(run=rerank(persona="HR"), persona_contact=True).values_list(
            "result__site_ref", flat=True
        )
    )
    assert "osm-n2" not in matches
