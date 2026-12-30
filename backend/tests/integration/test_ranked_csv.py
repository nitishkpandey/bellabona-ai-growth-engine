"""The CSV of a ranked run says what the page says: the same order, points, reasons and gaps.

All employers are invented. The points are added up by hand, as in test_saved_order.py.
"""

import csv
import io

import pytest
from django.contrib.auth.models import Permission, User
from django.urls import reverse

from crm.models import Contact
from discovery.models import Candidate, ResearchRank
from engines.lead_engine.export import _ranked_row, run_to_csv
from tests.integration.test_saved_order import (  # noqa: F401
    employers,
    fact,
    one_day,
    places,
    private_folder,
    rerank,
    researched,
    save,
)


def rows_of(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


@pytest.fixture
def run(employers, save):  # noqa: F811
    first, second, third = employers(3)
    canteen = fact(third, "canteen", "yes", scope="company")
    with_days = [*researched(second, role="Personalleiterin"), fact(second, "attendance", "yes")]
    save([*researched(first, role="CFO"), *with_days, *researched(third), canteen])
    return rerank(persona="HR")


def test_the_csv_has_the_order_and_points_of_the_page(run, admin_client):
    page = admin_client.get(f"/api/v1/leads/{run.pk}/").json()["top"]
    rows = rows_of(run_to_csv(run))
    assert len(rows) == run.results.count()
    shown = [(str(e["rank"]), e["name"], e["points"]) for e in page]
    assert [(r["rank"], r["company"], float(r["points"])) for r in rows][: len(page)] == shown
    assert float(rows[0]["points"]) == 49  # Size 14, delivery 10, office days 15, buyer 10.
    assert rows[0]["status"] == "ready" and rows[0]["qualified"] == "no"
    parts = ("size", "lunch", "office_days", "signals", "contact", "delivery")
    assert [float(rows[0][f"{part}_points"]) for part in parts] == [14, 0, 15, 0, 10, 10]


def test_the_csv_names_facts_gaps_and_the_place_they_are_about(run):
    first, *others = rows_of(run_to_csv(run))
    assert "on-site work is documented" in first["why"]
    assert "no current buying signal" in first["gaps"]
    assert first["buying_signals"] == "none found" and first["canteen"] == "unknown"
    assert first["staff"].endswith("(this office)")
    assert "yes (whole company)" in [row["canteen"] for row in others]
    assert first["contact_role"] == "Personalleiterin" and first["contact_fits_persona"] == "yes"
    assert "https://" in first["sources"]


def test_a_canteen_on_site_shows_the_points_it_costs(employers, save):  # noqa: F811
    (site,) = employers(1)
    save([*researched(site, role="Personalleiterin"), fact(site, "canteen", "yes")])
    (row,) = rows_of(run_to_csv(rerank(persona="HR")))
    points = {name: float(value) for name, value in row.items() if name.endswith("_points")}
    assert points["lunch_points"] == -25 and sum(points.values()) == float(row["points"])


def test_a_person_erased_after_the_run_is_not_in_its_csv(run):
    person = Contact.objects.get(role="Personalleiterin", company__name=_first(run))
    name = person.name
    assert name in run_to_csv(run)
    assert name not in run_to_csv(run, with_names=False)
    person.delete()
    row = rows_of(run_to_csv(run))[0]
    assert name not in str(row) and row["contact_fits_persona"] == "unknown"


def test_a_shortened_title_still_finds_its_person(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(researched(site, role="Leiter Personalwesen"))
    run = rerank(persona="HR")
    facts = ResearchRank.objects.get(run=run).why["facts"]
    assert {f["values"].get("role") for f in facts} >= {"Leiter Personal"}  # As the ranking says.
    (row,) = rows_of(run_to_csv(run))
    assert row["contact_name"] == Contact.objects.get().name
    assert row["contact_role"] == "Leiter Personalwesen"


def test_nobody_with_a_similar_title_takes_the_place_of_an_erased_person(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(researched(site, role="Leiter Personal"))
    run = rerank(persona="HR")
    person = Contact.objects.get()
    Contact.objects.create(
        company=person.company,
        name="Erfunden Andere",
        role="Leiter Personalwesen",
        source_url=person.source_url,
        checked_on=person.checked_on,
    )
    person.delete()
    (row,) = rows_of(run_to_csv(run))
    assert "Erfunden Andere" not in str(row) and row["contact_fits_persona"] == "unknown"


def test_a_colleague_with_the_same_title_never_replaces_an_erased_person(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(researched(site, role="Personalleiterin"))
    person = Contact.objects.get()
    colleague = Contact.objects.create(
        company=person.company,
        name="Zweite Erfunden",
        role=person.role,
        source_url=person.source_url,
        checked_on=person.checked_on,
    )
    run = rerank(persona="HR")
    (row,) = rows_of(run_to_csv(run))  # Both earn these points, so both are named.
    assert set(row["contact_name"].split(" / ")) == {person.name, colleague.name}
    person.delete()
    (row,) = rows_of(run_to_csv(run))
    assert colleague.name not in str(row) and "rank again" in row["contact_name"]


def test_a_canteen_alone_and_an_old_run_keep_their_points(employers, save):  # noqa: F811
    (site,) = employers(1)
    save([fact(site, "canteen", "yes")])
    run = rerank(persona="HR")
    (row,) = rows_of(run_to_csv(run))
    assert (float(row["points"]), float(row["lunch_points"])) == (-25, -25)
    rank = ResearchRank.objects.get(run=run)
    rank.why = {}  # As runs were saved before reasons were kept.
    row = _ranked_row(rank, erased_since=False)
    assert (row["points"], row["lunch_points"]) == (-25, -25)


def test_an_office_without_a_place_in_the_order_is_still_listed(employers, save, make_site):  # noqa: F811
    (site,) = employers(1)
    save(researched(site, role="Personalleiterin"))
    make_site("elsewhere")
    run = rerank(persona="HR")
    rows = rows_of(run_to_csv(run))
    assert [(r["rank"], r["status"], r["points"]) for r in rows[1:]] == [("", "not ranked", "")]
    assert rows[1]["company"] == "Test elsewhere" and len(rows) == run.results.count() == 2


def test_the_order_needs_its_own_right(run, client):
    names = ("view_campaignrun", "view_scoreresult", "view_contact", "view_researchrank")
    user = User.objects.create_user("limited", is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename__in=names[:3]))
    client.force_login(user)
    url = reverse("api-run-export", args=[run.pk])
    header = client.get(url).content.decode().lstrip("\ufeff").splitlines()[0].split(",")
    assert "score" in header and not {"points", "tied_with", "why"} & set(header)
    user.user_permissions.set(Permission.objects.filter(codename__in=names))
    assert "tied_with" in client.get(url).content.decode().splitlines()[0]


def test_a_missing_industry_is_named_on_the_overview(employers, save, admin_client):  # noqa: F811
    (site,) = employers(1)
    Candidate.objects.update(industry="")
    save(researched(site, role="Personalleiterin"))
    rerank(persona="HR")
    (campaign,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    assert campaign["employers"][0]["open"][0] == "industry"
    assert (campaign["ready"], campaign["not_ready"], campaign["listed"]) == (0, 1, 1)


def _first(run) -> str:
    return ResearchRank.objects.filter(run=run)[0].result.company_name


def test_the_overview_offers_the_csv_of_the_order_it_shows(run, admin_client, client):
    (campaign,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    assert campaign["links"]["export"] == reverse("api-run-export", args=[run.pk])
    answer = admin_client.get(campaign["links"]["export"])
    assert 'filename="leads-' in answer["Content-Disposition"]


def test_the_overview_says_in_a_few_words_what_to_find_out(run, admin_client):
    (campaign,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    first = campaign["employers"][0]
    assert first["open"] == ["canteen", "buying signal"]
    assert {"canteen here (the company has one)"} <= {
        word for employer in campaign["employers"] for word in employer["open"]
    }
    admin_client.cookies["lang"] = "de"
    (campaign,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    assert campaign["employers"][0]["open"] == ["Kantine", "Kaufsignal"]


def test_every_company_comes_with_its_website(run):
    """The brief asks for it. A place without one says so."""
    ids = list(run.results.order_by("site_ref").values_list("site_ref", flat=True))
    Candidate.objects.filter(candidate_id=ids[0]).update(website="https://ahorn.example")
    Candidate.objects.exclude(candidate_id=ids[0]).update(website="")
    found = {row["site_id"]: row["website"] for row in rows_of(run_to_csv(run))}
    assert found == {ids[0]: "https://ahorn.example", ids[1]: "unknown", ids[2]: "unknown"}
