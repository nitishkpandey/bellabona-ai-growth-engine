import csv
import io

from crm.models import Contact
from engines.lead_engine.export import run_to_csv
from engines.lead_engine.verification import run_campaign


def buyer(s, p):
    return Contact.objects.create(
        company=s.company,
        name=p + " Person",
        role=p,
        persona=p,
        lunch_authority="confirmed",
        source_url="https://example.com/t",
        checked_on="2026-12-27",
    )


def test_negative_fit(campaign, make_site, prove):
    s = make_site(
        site_staff=100,
        attendance_confirmed=False,
        delivery_confirmed=False,
        canteen="yes",
        lunch_dissatisfied=False,
    )
    for k, v in [
        ("site_staff", "100"),
        ("attendance", "no"),
        ("delivery", "no"),
        ("canteen", "yes"),
        ("lunch_dissatisfaction", "no"),
        ("genuine_interest", "yes"),
    ]:
        prove(s, k, v)
    buyer(s, campaign.persona)
    r = run_campaign(campaign, "research").results.get()
    assert not r.qualified, (r.eligibility, r.score, r.qualified)


def test_export_persona(campaign, make_site, prove):
    s = make_site(site_staff=100)
    prove(s, "site_staff", "100")
    buyer(s, "CFO")
    b = buyer(s, campaign.persona)
    r = run_campaign(campaign, "research")
    row = next(csv.DictReader(io.StringIO(run_to_csv(r))))
    assert row["contact_name"] == b.name


def test_conflicting_canteen(campaign, make_site, prove):
    s = make_site(site_staff=100, canteen="reported")
    prove(s, "site_staff", "100")
    prove(s, "canteen", "yes")
    prove(s, "canteen", "no", source_url="https://example.com/b")
    r = run_campaign(campaign, "research").results.get()
    assert r.eligibility == "review"
