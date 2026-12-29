"""Five invented employers for tests that need a filled database. The app itself has none.

As a command, for tests that start the app: python manage.py shell -c "from tests.examples import
load; load()"
"""

import datetime as dt
import json
from collections import Counter

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crm.models import Campaign
from crm.safety import EXAMPLE
from discovery.models import Candidate, DiscoveryRun
from engines.lead_engine import shortlist
from engines.lead_engine.discovery import site_for
from engines.lead_engine.research import import_facts
from planning.refresh import refresh

EMPLOYERS = settings.TEST_DATA_DIR / "examples.json"


@transaction.atomic
def load() -> None:
    campaign = Campaign.objects.get()
    data = json.loads(EMPLOYERS.read_text(encoding="utf-8"))
    for place in data["cities"]:
        run = DiscoveryRun.objects.create(
            campaign=campaign,
            city=place["city"],
            region=place["region"],
            radius_km=campaign.radius_km,
            source={"attribution": data["note"], "licence": "none, invented"},
        )
        for employer in place["employers"]:
            assert employer["id"].startswith(EXAMPLE)  # It carries the label.
            item = Candidate.objects.create(
                campaign=campaign,
                search_city=run.city,
                candidate_id=employer["id"],
                run=run,
                name=employer["name"],
                industry=employer["industry"],
                office_type="invented example",
                address=employer["address"],
                city=run.city,
                website=f"https://example.com/{employer['id']}",
                status=Candidate.Status.EMPLOYER,
            )
            facts = shortlist.parse_facts(_rows(employer), {item.candidate_id})
            import_facts(site_for(item), facts[item.candidate_id], Counter())
    refresh(campaign)


def _rows(employer: dict) -> list[dict]:
    """The facts as rows of the research table, so that they pass the same checks."""
    today = timezone.localdate()
    rows = []
    for fact in employer["facts"]:
        value = fact.get("value", employer["address"])
        days = fact.get("event_days_ago")
        rows.append(
            {
                "site_id": employer["id"],
                "field": fact["field"],
                "value": value,
                "person": fact.get("person", ""),
                "scope": "site",
                "source_url": f"https://example.com/{employer['id']}/{fact['field']}",
                "excerpt": f"Invented example: {value}",
                "event_date": "" if days is None else str(today - dt.timedelta(days=days)),
                "reported_on": "",
                "checked_on": str(today),
                "method": "manual",
            }
        )
    return rows
