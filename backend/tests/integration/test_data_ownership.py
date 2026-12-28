"""Who a person and a company are, who owns a fact, and how long requests are kept."""

import datetime as dt
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import DatabaseError
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from crm import contacts
from crm.models import Company, Contact, ErasedContact, Evidence
from discovery import research
from discovery.models import Candidate, DiscoveryRun
from discovery.names import hide_names
from discovery.shortlist import FactProblem, parse_facts
from engines.inbound_engine import lead_capture
from engines.lead_engine import discovery
from inbound.models import Lead
from inbound.transfer import import_lines, leads_as_lines
from inbound.views import health

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 12, 28)
URL = "https://alpha.example/team"


@pytest.fixture
def company():
    return Company.objects.create(data_class="research", company_id="alpha", name="Alpha GmbH")


def add(company, name, role="Personalleiterin"):
    return contacts.add_contact(company, name, role, URL, TODAY)


@pytest.mark.parametrize(
    "spelling",
    ["Dr. Erika Müller", "Erika Mueller", "Frau Erika Müller", "Müller, Erika", "Erika M. MÜLLER"],
)
def test_a_deleted_person_does_not_return_in_another_spelling(company, spelling):
    add(company, "Erika Müller").delete()
    assert add(company, spelling) is None
    assert add(company, "Erika Möller")  # Somebody else.


def test_an_erasure_remembered_the_old_way_still_counts(company):
    ErasedContact.objects.create(key=contacts._old_key(company, "Dr. Erika Müller"))
    assert add(company, "Dr. Erika Müller") is None


def test_two_spellings_are_one_contact(company):
    assert add(company, "Erika Müller") == add(company, "Dr. Erika Mueller")
    assert Contact.objects.count() == 1


@pytest.mark.parametrize(
    "role",
    ["Personalleiterin, Tel. 0911 123456", "Personalleiterin +49 911 1", "Personalleiterin a@b.de"],
)
def test_no_telephone_number_or_address_is_kept_with_a_role(company, role):
    assert add(company, "Erika Müller", role).role == "Personalleiterin"
    if "@" not in role:  # An address there is refused as a whole.
        assert (
            parse_facts([fact("Erika Müller", role)], {"a"})["a"][0]["value"] == "Personalleiterin"
        )


def test_a_role_that_is_only_a_number_is_refused():
    with pytest.raises(FactProblem, match="required"):
        parse_facts([fact("Erika Müller", "0911 123456")], {"a"})


def fact(person, role="Personalleiterin"):
    row = {"site_id": "a", "field": "contact", "value": role, "scope": "site", "person": person}
    row |= {"source_url": URL, "excerpt": "x", "event_date": "", "checked_on": "2026-12-28"}
    return {**row, "method": "manual", "reported_on": ""}


def test_a_replacement_in_the_same_role_is_added(make_site):
    from collections import Counter

    site, left = make_site("a"), Counter()

    def load(person):
        research.import_facts(site, parse_facts([fact(person)], {"a"})["a"], left)
        return {c.name for c in site.company.contacts.all()}

    assert load("Erika Müller") == {"Erika Müller"}
    assert load("Max Beispiel") == {"Erika Müller", "Max Beispiel"}
    site.company.contacts.get(name="Erika Müller").delete()
    assert load("Erika Mueller") == {"Max Beispiel"}
    assert left["contact"] == 1


def test_names_are_hidden_in_both_spellings():
    assert hide_names("Fragen an Erika Mueller", ["Erika Müller"]) == "Fragen an [name removed]"
    assert hide_names("Fragen an Jörg Weiß", ["Joerg Weiss"]) == "Fragen an [name removed]"


@pytest.fixture
def place(campaign):
    run = DiscoveryRun.objects.create(
        campaign=campaign, city="Bremen", region="B", radius_km=5, source={}
    )

    def make(ref, city, website=""):
        return Candidate.objects.create(
            run=run, candidate_id=f"osm-n{ref}", name="Alpha GmbH", office_type="it", city=city,
            address="Weg 1", website=website, status="employer",
        )  # fmt: skip

    return make


@pytest.mark.parametrize(
    ("city", "website", "shared"),
    [
        ("Nürnberg", "", True),
        ("Bremen", "", False),
        ("Bremen", "https://other.example", False),
        ("Bremen", "http://www.alpha.example/bremen", True),
    ],
)
def test_companies_of_the_same_name_share_contacts_only_if_they_are_one(
    place, city, website, shared
):
    first = discovery.site_for(place(1, "Nürnberg", "https://alpha.example")).company
    second = discovery.site_for(place(2, city, website)).company
    assert (first == second) is shared


def test_a_row_edited_by_a_person_belongs_to_that_person(admin_client, make_site):
    row = Evidence.objects.create(
        site=make_site("a"), field="canteen", value="no", scope="city", source_url=URL,
        confidence="reported", checked_on=TODAY, origin="read",
    )  # fmt: skip
    form = {"site": row.site_id, "field": "canteen", "value": "yes", "scope": "city"}
    form |= {"source_url": URL, "confidence": "reported", "checked_on": "2026-12-28"}
    page = reverse("admin:crm_evidence_change", args=[row.pk])
    assert admin_client.post(page, form).status_code == 302
    row.refresh_from_db()
    assert (row.value, row.origin) == ("yes", "imported")


def test_the_migration_leaves_rows_that_a_person_edited(place, make_site, admin_user):
    import importlib

    from django.apps import apps

    site = discovery.site_for(place(1, "Nürnberg"))
    Candidate.objects.update(audit={"pages": {"home": URL}})
    values = {
        "site": site,
        "scope": "city",
        "source_url": URL,
        "checked_on": TODAY,
        "confidence": "reported",
    }
    read = Evidence.objects.create(field="canteen", value="no", **values)
    edited = Evidence.objects.create(field="canteen", value="yes", **values)
    LogEntry.objects.create(
        user=admin_user, content_type=ContentType.objects.get_for_model(Evidence),
        object_id=str(edited.pk), object_repr="x", action_flag=CHANGE,
    )  # fmt: skip
    name = next(Path(research.__file__).parent.glob("migrations/0002*.py")).stem
    importlib.import_module(f"discovery.migrations.{name}").name_the_reader(apps, None)
    read.refresh_from_db()
    edited.refresh_from_db()
    assert (read.origin, edited.origin) == ("read", "imported")


@pytest.fixture
def leads(settings):
    settings.HOSTING, settings.LEAD_KEEP_DAYS = None, 14
    for key, days in (("old", 16), ("new", 2)):
        lead = Lead.objects.create(
            submission_key=key, name="T", company="D", email=f"{key}@example.org", headcount=2
        )
        Lead.objects.filter(pk=lead.pk).update(created_at=timezone.now() - timedelta(days=days))


def test_the_private_copy_expires_too(leads, run_command, admin_client):
    assert "old@" not in leads_as_lines()
    assert "Removed 1" in run_command("remove_expired_leads")
    assert Lead.objects.get().submission_key == "new"
    page = admin_client.get(reverse("admin:inbound_lead_changelist")).content.decode()
    assert "Delete on" in page


def test_the_server_starts_the_hourly_cleanup_in_its_own_process(monkeypatch, settings):
    import runpy

    started = []
    monkeypatch.setattr(lead_capture, "clean_up_every", started.append)
    hooks = runpy.run_path(str(settings.BASE_DIR / "deploy/gunicorn_hooks.py"))
    assert started == []  # Loading the settings starts nothing. Only a running worker does.
    hooks["post_worker_init"](None)
    assert started == [3600]
    start = (settings.BASE_DIR / "deploy/start.sh").read_text()
    assert "--config deploy/gunicorn_hooks.py" in start


def test_an_expired_lead_is_not_imported_again(leads, settings):
    settings.LEAD_KEEP_DAYS = 30
    text = leads_as_lines()
    settings.LEAD_KEEP_DAYS = 14
    Lead.objects.all().delete()
    counts = import_lines(text.splitlines())
    assert (counts["new"], counts["expired"]) == (1, 1)


def test_a_failed_cleanup_is_visible_and_the_export_still_leaves_it_out(
    leads, settings, monkeypatch
):
    settings.HOSTING = {"keep_days": 14}

    def fail(days):
        raise DatabaseError("locked")

    monkeypatch.setattr("inbound.views.remove_expired", fail)
    answer = health(RequestFactory().get("/health/"))
    assert b"cleanup failed" in answer.content
    assert "old@" not in leads_as_lines()


def test_the_cleanup_runs_by_itself(monkeypatch):
    ran = threading.Event()
    calls = []

    def once(days):
        calls.append(1)
        if len(calls) == 2:
            ran.set()

    monkeypatch.setattr(lead_capture, "remove_expired", once)
    monkeypatch.setattr(
        lead_capture, "connection", type("C", (), {"close": staticmethod(lambda: 0)})
    )
    lead_capture.clean_up_every(0.01)
    assert ran.wait(2)


def test_an_overlong_advert_identifier_is_ignored():
    from inbound.views import _creative_from_link

    read = lambda value: _creative_from_link(RequestFactory().get("/", {"creative_id": value}))  # noqa: E731
    assert (read("a" * 64), read("a" * 65)) == ("a" * 64, "")
