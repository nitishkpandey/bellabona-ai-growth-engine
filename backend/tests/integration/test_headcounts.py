"""Five different headcounts exist. Only the one for the exact site may decide anything."""

from crm.models import Company
from engines.lead_engine.verification import run_campaign


def test_wider_headcounts_are_separate_and_never_stand_in_for_the_site(campaign, make_site):
    site = make_site(city_staff=1200, daily_attendance=300)
    Company.objects.filter(pk=site.company_id).update(company_staff=5000, global_staff=8000)
    result = run_campaign(campaign, "research").results.get()
    assert (result.size, result.score, result.site_staff) == ("review", 0, None)
