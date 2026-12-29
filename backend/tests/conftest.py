import copy
import json

import pytest
from django.conf import settings


def load(name, directory=None):
    return json.loads(((directory or settings.TEST_DATA_DIR) / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Any attempt to open a network connection fails the test."""

    def refuse(*args, **kwargs):
        raise AssertionError("The default test suite must not use the network.")

    monkeypatch.setattr("socket.socket.connect", refuse)
    monkeypatch.setattr("socket.getaddrinfo", refuse)


@pytest.fixture(autouse=True)
def without_a_built_dashboard(settings, tmp_path_factory):
    """Built files on this computer must not change a result. test_dashboard.py brings its own."""
    settings.DASHBOARD_DIST = tmp_path_factory.getbasetemp() / "no-dashboard"


@pytest.fixture(autouse=True)
def without_the_launch_ads(settings):
    """Drawing all 60 takes two minutes. A test that needs ads names a few of its own."""
    settings.LAUNCH_ADS = {}


@pytest.fixture
def config():
    """The shipped campaign for an office manager, as the test companies' contacts are."""
    return {
        **copy.deepcopy(load("campaign.json", settings.CAMPAIGNS_DIR)),
        "persona": "Office Manager",
    }


@pytest.fixture
def cases():
    return {case["id"]: case for case in load("acceptance.json")}


@pytest.fixture
def run_command():
    from io import StringIO

    from django.core.management import call_command

    def call(*args, **options):
        out = StringIO()
        call_command(*args, stdout=out, **options)
        return out.getvalue()

    return call


@pytest.fixture
def campaign(db, run_command, config, tmp_path_factory):
    from crm.models import Campaign

    path = tmp_path_factory.mktemp("campaign") / "campaign.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    run_command("import_campaign", str(path))
    return Campaign.objects.get()


@pytest.fixture
def research(campaign, run_command):
    run_command("import_sites", str(settings.CAMPAIGNS_DIR / "sites.example.csv"))
    return campaign


@pytest.fixture
def synthetic(campaign, run_command):
    run_command("import_development", campaign=campaign.version)
    return campaign


@pytest.fixture
def make_site(campaign):
    """A fictional research-class site, for rules that need verified evidence."""
    from crm.models import Company, Site

    def make(site_id="t1", **values):
        company, _ = Company.objects.get_or_create(
            data_class="research", company_id=f"c-{site_id}", defaults={"name": f"Test {site_id}"}
        )
        defaults = {
            "city": campaign.city,
            "search_city": campaign.city,
            "data_class": "research",
            "agency_listing": False,
        }
        return Site.objects.create(site_id=site_id, company=company, **{**defaults, **values})

    return make


@pytest.fixture
def prove():
    from crm.models import Evidence

    def add(site, field, value, **values):
        defaults = {
            "scope": "site",
            "confidence": "verified",
            "source_url": "https://example.com/a",
            "checked_on": "2026-12-27",
        }
        return Evidence.objects.create(
            site=site, field=field, value=value, **{**defaults, **values}
        )

    return add


@pytest.fixture
def development_file(tmp_path):
    """Write synthetic rows. A value of ... leaves that field out."""

    def write(*rows):
        base = {
            "synthetic": True,
            "site_id": "q",
            "company_id": "q",
            "site_staff": 90,
            "agency_listing_for_client": False,
        }
        merged = [{k: v for k, v in {**base, **row}.items() if v is not ...} for row in rows]
        path = tmp_path / "rows.json"
        path.write_text(json.dumps({"rows": merged}))
        return str(path)

    return write


@pytest.fixture
def sites_file(tmp_path):
    """A copy of the research CSV with changes to its first row."""
    import csv

    def write(**changes):
        source = settings.CAMPAIGNS_DIR / "sites.example.csv"
        with source.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        rows[0].update(changes)
        path = tmp_path / "sites-changed.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return str(path)

    return write


@pytest.fixture(autouse=True)
def fresh_request_counts():
    """Requests per visitor are counted in memory, which would otherwise carry over."""
    from django.core.cache import cache

    cache.clear()
