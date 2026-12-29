import csv
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import connections, transaction
from django.forms.models import model_to_dict

from crm.contacts import add_contact, is_erased
from crm.management.commands._shared import find_campaign
from crm.models import (
    Campaign,
    Company,
    Contact,
    DataClass,
    ErasedContact,
    Evidence,
    Site,
)
from crm.safety import EXAMPLE
from discovery.models import Candidate, DiscoveryRun
from engines.lead_engine.deduplication import split_name
from planning.refresh import refresh

SOURCE = "research_source"


class Command(BaseCommand):
    help = (
        "Bring the researched companies of another database of this app into the CRM. Records "
        "that are there already stay as they are, so it can be repeated. The other database is "
        "only read. Accounts, runs, drafts, reviews, calls and requests are not taken over."
    )

    def add_arguments(self, parser):
        parser.add_argument("source", type=Path, nargs="+", help="SQLite files inside var/.")
        parser.add_argument(
            "--withhold",
            type=Path,
            help="CSV with company, role and source_host of contacts that must not be used.",
        )
        parser.add_argument("--campaign", help="Campaign version. Optional if there is only one.")

    @transaction.atomic  # All files or none.
    def handle(self, *args, source, withhold, campaign, **options):
        campaign = find_campaign(campaign)
        flagged = _read_flagged(withhold) if withhold else []
        new = Counter()
        for path in [_checked(name) for name in source]:
            new += self._read(path, campaign)
            self.stdout.write(f"{path.name} is read.")
        new += _withhold(flagged)
        if set_aside := Candidate.objects.filter(candidate_id__startswith=EXAMPLE).count():
            self.stdout.write(
                f"Invented examples set aside: {set_aside}. Their runs, drafts and reviews stay on "
                "file, marked as invented. New runs hold real companies only."
            )
        for name, number in new.items():
            self.stdout.write(f"{name}: {number}")
        if not any(new[name] for name in ("new companies", "new facts", "new contacts")):
            self.stdout.write("Nothing new, so there is no new run.")
            return
        done = refresh(campaign)
        drafts = len(done.batch.drafts) if done.batch else 0
        self.stdout.write(
            f"New run with {done.run.results.count()} offices and {drafts} drafts for review. "
            f"Nothing was sent. {done.problem}".strip()
        )

    def _read(self, path: Path, campaign: Campaign) -> Counter:
        with tempfile.TemporaryDirectory(dir=settings.VAR_DIR) as folder:
            copy = Path(folder) / "copy.sqlite3"
            _copy(path, copy)
            connections.databases[SOURCE] = {**connections.databases["default"], "NAME": str(copy)}
            try:
                return self._import(campaign)
            finally:
                connections[SOURCE].close()
                del connections[SOURCE]
                del connections.databases[SOURCE]

    def _import(self, campaign: Campaign) -> Counter:
        new = Counter()
        for row in ErasedContact.objects.using(SOURCE):
            ErasedContact.objects.get_or_create(key=row.key)
        _discoveries(campaign, new)
        companies, fresh = _companies(new)
        sites = {}
        for site in Site.objects.using(SOURCE).filter(company__in=companies):
            values = _values(site, "company") | {"company": companies[site.company_id]}
            key = {"data_class": site.data_class, "site_id": site.site_id}
            found, created = Site.objects.get_or_create(**key, defaults=values)
            if found.company_id != companies[site.company_id].pk:
                raise CommandError(f"{site.site_id} belongs to another company here.")
            if created:  # What is here already may have been corrected, so it stays as it is.
                sites[site.pk] = found
            new["new offices"] += created
        copies = {}
        for fact in Evidence.objects.using(SOURCE).filter(site__in=sites):
            values = _values(fact, "site") | {"origin": fact.origin}
            copies[fact.pk] = Evidence.objects.create(site=sites[fact.site_id], **values)
            new["new facts"] += 1
        new["new contacts"] += 0
        for company in companies.values():
            for contact in company.contacts.all():
                if is_erased(company, contact.name):  # Erased in the other database.
                    contact.delete()
                    new["contacts erased"] += 1
        for contact in Contact.objects.using(SOURCE).filter(company__in=fresh):
            company = companies[contact.company_id]
            before = company.contacts.count()
            values = contact.name, contact.role, contact.source_url, contact.checked_on
            added = add_contact(company, *values)
            if added:
                facts = contact.named_in.values_list("pk", flat=True)
                added.named_in.add(*(copies[pk] for pk in facts if pk in copies))
            new["new contacts"] += company.contacts.count() - before
        return new


def _read_flagged(path: Path) -> list[dict]:
    try:
        with path.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
    except OSError as error:
        raise CommandError(f"The list {path.name} cannot be read.") from error
    needed = ("company", "role", "source_host")
    if not rows or any(not (row.get(name) or "").strip() for row in rows for name in needed):
        raise CommandError(f"The list {path.name} needs company, role and source_host in each row.")
    return rows


def _withhold(flagged: list[dict]) -> Counter:
    """Deletes these contacts. That also keeps every later import from restoring them."""
    new, used = Counter(), []
    everyone = Contact.objects.filter(company__data_class=DataClass.RESEARCH)
    for contact in everyone.select_related("company") if flagged else ():
        if fitting := [row for row in flagged if _is_flagged(contact, row)]:
            contact.delete()
            new["contacts withheld"] += 1
            used += [row for row in fitting if row not in used]
    if unused := len(flagged) - len(used):
        new["rows of the list that fit nobody on file"] = unused
    return new


def _is_flagged(contact: Contact, row: dict) -> bool:
    """The list may shorten a company's name, so the role and the website must fit too."""
    short, full = split_name(row["company"])[0], split_name(contact.company.name)[0]
    host = urlsplit(contact.source_url).hostname or ""
    wanted = row["source_host"].strip().lower()
    return (
        (full == short or full.startswith(f"{short} "))
        and contact.role.casefold().startswith(row["role"].strip().casefold())
        and (host == wanted or host.endswith(f".{wanted}"))
    )


def _checked(source: Path) -> Path:
    path, target = source.resolve(), Path(settings.DATABASES["default"]["NAME"]).resolve()
    if not path.is_file() or not path.is_relative_to(settings.VAR_DIR.resolve()):
        raise CommandError("Name an existing database file inside var/.")
    if path == target:
        raise CommandError("This is the CRM itself.")
    return path


def _copy(path: Path, copy: Path) -> None:
    """Bring a copy to today's tables. The original stays exactly as it is."""
    try:
        with (
            closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as old,
            closing(sqlite3.connect(copy)) as new,
        ):
            old.backup(new)
            tables = {row[0] for row in new.execute("SELECT name FROM sqlite_master")}
    except sqlite3.Error as error:
        raise CommandError(f"{path.name} is not a readable database.") from error
    if not {"crm_company", "discovery_candidate", "django_migrations"} <= tables:
        raise CommandError(f"{path.name} is not a database of this app.")
    done = subprocess.run(  # noqa: S603 - our own program, no shell
        [sys.executable, str(settings.BASE_DIR / "manage.py"), "migrate", "-v0"],
        env={**os.environ, "BACKEND_DB": str(copy)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    if done.returncode:
        raise CommandError(f"{path.name} cannot be brought to today's tables.")


def _values(row, *left_out: str) -> dict:
    return model_to_dict(row, exclude=["id", *left_out])


def _discoveries(campaign: Campaign, new: Counter) -> None:
    runs = DiscoveryRun.objects.using(SOURCE).exclude(candidates__candidate_id__startswith=EXAMPLE)
    for old in runs.order_by("created_at"):
        run = DiscoveryRun.objects.filter(
            campaign=campaign, city=old.city, created_at=old.created_at
        ).first()
        if not run:
            run = DiscoveryRun.objects.create(campaign=campaign, **_values(old, "campaign"))
            DiscoveryRun.objects.filter(pk=run.pk).update(created_at=old.created_at)
        known = set(
            Candidate.objects.filter(campaign=campaign, search_city=old.city).values_list(
                "candidate_id", flat=True
            )
        )
        rows = [
            Candidate(campaign=campaign, run=run, **_values(item, "campaign", "run"))
            for item in old.candidates.using(SOURCE)
            if item.candidate_id not in known and not item.candidate_id.startswith(EXAMPLE)
        ]
        Candidate.objects.bulk_create(rows)
        new["new places on the map"] += len(rows)


def _companies(new: Counter) -> tuple[dict[int, Company], list[int]]:
    """The company here for each one there, and which are new. IDs stay: erasures need them."""
    found, fresh = {}, []
    invented = Site.objects.using(SOURCE).filter(site_id__startswith=EXAMPLE).values("company")
    rows = Company.objects.using(SOURCE).filter(data_class=DataClass.RESEARCH)
    for old in rows.exclude(pk__in=invented):
        key = {"data_class": old.data_class, "company_id": old.company_id}
        company, created = Company.objects.get_or_create(**key, defaults=_values(old))
        if split_name(company.name) != split_name(old.name):
            raise CommandError(f"The ID {old.company_id} stands for different companies.")
        found[old.pk] = company
        new["new companies"] += created
        fresh += [old.pk] * created
    return found, fresh
