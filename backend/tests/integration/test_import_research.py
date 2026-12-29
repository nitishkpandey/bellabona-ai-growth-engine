"""Companies researched in another database of this app come into the CRM, once and complete.

It uses database files and the real commands, as a person would.
"""

import csv
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
from django.conf import settings

TABLES = ("crm_company", "crm_site", "crm_evidence", "crm_contact", "crm_campaignrun")


class Crm:
    def __init__(self, var):
        self.var, self.file = var, var / "crm.sqlite3"

    def __call__(self, *words, works=True):
        env = {**os.environ, "BACKEND_VAR": str(self.var), "BACKEND_DB": str(self.file)}
        done = subprocess.run(  # noqa: S603 - our own program, no shell
            [sys.executable, "manage.py", *map(str, words)],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert (done.returncode == 0) == works, done.stderr
        return done.stdout + done.stderr

    def rows(self, query):
        with closing(sqlite3.connect(self.file)) as file, file:
            return file.execute(query).fetchall()

    def counts(self):
        return [self.rows(f"SELECT count(*) FROM {table}")[0][0] for table in TABLES]  # noqa: S608


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """A pilot database with the five public companies, and an empty CRM."""
    pilot, empty = (Crm(tmp_path_factory.mktemp(name)) for name in ("pilot", "empty"))
    for crm in (pilot, empty):
        crm("migrate", "-v0")
        crm("import_campaign")
    pilot("import_sites", settings.CAMPAIGNS_DIR / "sites.example.csv")
    return pilot, empty


@pytest.fixture
def crm(made, tmp_path):
    pilot, empty = made
    shutil.copy(empty.file, tmp_path / "crm.sqlite3")
    shutil.copy(pilot.file, tmp_path / "pilot.sqlite3")
    return Crm(tmp_path)


def test_everything_comes_over_once_and_the_other_file_stays_as_it_is(crm):
    pilot = crm.var / "pilot.sqlite3"
    before = pilot.read_bytes()
    text = crm("import_research", pilot)
    assert "new companies: 5" in text and "New run with 5 offices" in text
    first = crm.counts()
    assert first[:2] == [5, 5] and first[2] > 0 and first[3] > 0 and first[4] == 1
    crm.rows("UPDATE crm_site SET address = 'Changed here 1' WHERE id = 1")
    crm.rows("UPDATE crm_evidence SET value = 'Corrected here' WHERE id = 1")
    crm.rows("UPDATE crm_contact SET role = 'Corrected here' WHERE id = 1")
    assert "Nothing new, so there is no new run." in crm("import_research", pilot)
    assert crm.counts() == first
    assert crm.rows("SELECT address FROM crm_site WHERE id = 1") == [("Changed here 1",)]
    assert pilot.read_bytes() == before
    assert sorted(path.name for path in crm.var.glob("tmp*")) == []  # The copy is gone.


def test_a_flagged_or_erased_person_stays_out_for_good(crm):
    pilot, flagged = crm.var / "pilot.sqlite3", crm.var / "flagged.csv"
    with closing(sqlite3.connect(pilot)) as file:
        people = file.execute(
            "SELECT company.name, role, source_url FROM crm_contact"
            " JOIN crm_company company ON company.id = crm_contact.company_id"
            " ORDER BY crm_contact.id"
        ).fetchall()
    name, role, address = people[0]
    with flagged.open("w", encoding="utf-8", newline="") as file:
        rows = [("company", "role", "source_host"), (name, role, address.split("/")[2])]
        rows.append(("Unknown GmbH", "HR", "unknown.example"))
        csv.writer(file).writerows(rows)
    text = crm("import_research", pilot, "--withhold", flagged)
    assert "the list that fit nobody on file: 1" in text  # A typing mistake must be seen.
    assert "contacts withheld: 1" in text and crm.counts()[3] == len(people) - 1
    crm("import_research", pilot)  # Without the list.
    assert crm.counts()[3] == len(people) - 1


def test_a_person_erased_in_the_other_database_goes_here_too(crm):
    pilot = Crm(crm.var)
    pilot.file = crm.var / "pilot.sqlite3"
    crm("import_research", pilot.file)
    before = crm.counts()[3]
    pilot("shell", "-v0", "-c", "from crm.models import *; Contact.objects.first().delete()")
    assert "contacts erased: 1" in crm("import_research", pilot.file)
    assert crm.counts()[3] == before - 1


def test_a_conflict_halfway_changes_nothing(crm):
    pilot = crm.var / "pilot.sqlite3"
    with closing(sqlite3.connect(pilot)) as file:
        last = file.execute("SELECT company_id FROM crm_company ORDER BY id DESC").fetchone()[0]
    crm(
        *("shell", "-v0", "-c"),
        "from crm.models import *; Company.objects.create("
        f"company_id={last!r}, data_class='research', name='Another company')",
    )
    before = crm.counts()
    assert "different companies" in crm("import_research", pilot, works=False)
    assert crm.counts() == before


def test_what_cannot_be_used_changes_nothing(crm):
    pilot, notes = crm.var / "pilot.sqlite3", crm.var / "notes.sqlite3"
    notes.write_text("not a database")
    outside = crm.var.parent / f"{crm.var.name}-outside.sqlite3"
    shutil.copy(pilot, outside)
    flagged = crm.var / "flagged.csv"
    flagged.write_text("company\nSomebody GmbH\n")
    assert "inside var/" in crm("import_research", crm.var / "missing.sqlite3", works=False)
    assert "inside var/" in crm("import_research", outside, works=False)
    assert "the CRM itself" in crm("import_research", crm.file, works=False)
    assert "not a readable database" in crm("import_research", notes, works=False)
    text = crm("import_research", pilot, "--withhold", flagged, works=False)
    assert "company, role and source_host" in text
    assert crm.counts() == [0] * 5


def test_research_never_joins_the_invented_examples(crm):
    crm(
        *("shell", "-v0", "-c"),
        "from crm.models import Campaign; from discovery.models import *;"
        "c = Campaign.objects.get();"
        "r = DiscoveryRun.objects.create(campaign=c, city='X', region='X', radius_km=1, source={});"
        "Candidate.objects.create(campaign=c, run=r, candidate_id='example-x', name='X')",
    )
    text = crm("import_research", crm.var / "pilot.sqlite3", works=False)
    assert "invented example companies" in text and crm.counts()[0] == 0
