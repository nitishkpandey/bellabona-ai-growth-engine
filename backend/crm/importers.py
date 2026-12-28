"""Repeatable imports. Each file is applied completely or not at all."""

import csv
import json
from datetime import date
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.text import slugify

from engines.lead_engine.names import hide_page, with_last_names

from .contacts import add_contact, plain_role
from .coverage import same_place
from .models import Campaign, Company, DataClass, Evidence, Site


class ImportProblem(Exception):
    """A message for the person running the import."""


def _explain(error: ValidationError) -> str:
    return "; ".join(error.messages)


# --- campaign ------------------------------------------------------------------------------


def _campaign_values(data: dict) -> dict:
    allowed = {*Campaign.PLAIN, *Campaign.LATER, "offer", "weights"}
    required = {*Campaign.PLAIN, "offer", "weights"}
    if unknown := set(data) - allowed:
        raise ImportProblem(f"Unknown campaign settings: {', '.join(sorted(unknown))}")
    if missing := required - set(data):
        raise ImportProblem(f"Missing campaign settings: {', '.join(sorted(missing))}")
    if not isinstance(data["weights"], dict) or not isinstance(data["offer"], dict):
        raise ImportProblem("Weights and offer must contain named values.")
    if set(data["weights"]) != set(Campaign.WEIGHTS) or set(data["offer"]) != set(Campaign.OFFER):
        raise ImportProblem("Weights or offer have missing or unknown entries.")
    return {
        **{name: data[name] for name in Campaign.PLAIN},
        **{f"offer_{k}": v for k, v in data["offer"].items()},
        **{f"weight_{k}": v for k, v in data["weights"].items()},
        "later_settings": {k: data[k] for k in Campaign.LATER if k in data},
        "source_region": data["region"],
    }


@transaction.atomic
def import_campaign(path: Path, update: bool = False) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ImportProblem("The campaign file must contain named settings.")
    values = _campaign_values(data)
    campaign = Campaign.objects.filter(version=values["version"]).first()
    if campaign and campaign.as_settings() == data:
        return f"Campaign {campaign.version}: unchanged."
    if campaign and not update:
        raise ImportProblem(
            f"Campaign {campaign.version} was edited since the import. "
            "Use --update to replace those edits with the file."
        )
    status = "updated" if campaign else "created"
    if campaign and same_place(campaign.source_city, values["source_city"]):
        # A new region in the file does not mean research for that region exists.
        values["source_region"] = campaign.source_region
    campaign = campaign or Campaign()
    for name, value in values.items():
        setattr(campaign, name, value)
    try:
        campaign.save()
    except ValidationError as error:
        raise ImportProblem(_explain(error)) from error
    return f"Campaign {campaign.version}: {status}."


# --- research sites ------------------------------------------------------------------------

SITE_COLUMNS = {
    "employer",
    "city",
    "listed_address",
    "industry",
    "local_staff_band",
    "staff_at_this_address",
    "canteen",
    "public_executive",
    "role",
    "checked",
    "local_source",
    "executive_and_address_source",
    "site_id",
    "evidence_scope",
    "meal_source",
}
# Published wording -> campaign wording. Anything else keeps its published name.
INDUSTRY_NAMES = {"it": "technology"}
CANTEEN = {
    "": Site.Canteen.UNKNOWN,
    "unknown": Site.Canteen.UNKNOWN,
    "yes": Site.Canteen.YES,
    "no": Site.Canteen.NO,
    "reported_at_site": Site.Canteen.REPORTED,
}


def _staff(text: str) -> int | None:
    if text.strip().lower() in ("", "unknown"):
        return None
    if not (text.isascii() and text.isdigit()):
        raise ImportProblem(f"'{text}' is not a staff number or 'unknown'")
    return int(text)


def _import_site(
    row: dict, search_city: str | None, update: bool
) -> tuple[str, list[str], list[str]]:
    """Return the status, changed descriptive fields, and reviewer values that were kept."""
    if row["canteen"] not in CANTEEN:
        raise ImportProblem(f"'{row['canteen']}' is not a known canteen status")
    published = row["industry"].strip()
    company_values = {
        "name": row["employer"],
        "industry": INDUSTRY_NAMES.get(published.lower(), published.lower()),
        "industry_as_published": published,
    }
    site_values = {
        "city": row["city"],
        "address": row["listed_address"],
        "city_staff_band": row["local_staff_band"],
        "search_city": search_city or row["city"],
    }
    # Set once. A reviewer may change these later, so an import never overwrites them.
    reviewed = {
        "canteen": CANTEEN[row["canteen"]],
        "site_staff": _staff(row["staff_at_this_address"]),
    }
    company, _ = Company.objects.get_or_create(
        data_class=DataClass.RESEARCH, company_id=slugify(row["employer"]), defaults=company_values
    )
    site, created = Site.objects.get_or_create(
        data_class=DataClass.RESEARCH,
        site_id=row["site_id"],
        defaults={
            **site_values,
            **reviewed,
            "company": company,
            # Each row cites the employer's own legal notice, so it is not an agency advert.
            "agency_listing": False,
        },
    )
    if site.company_id != company.pk:
        raise ImportProblem(f"already belongs to {site.company.name}")
    changes = []
    for record, values in ((company, company_values), (site, site_values)):
        changed = [name for name, value in values.items() if getattr(record, name) != value]
        changes += changed
        if changed and update:
            for name in changed:
                setattr(record, name, values[name])
            record.save()

    kept = [name for name, value in reviewed.items() if getattr(site, name) != value]
    checked = date.fromisoformat(row["checked"])
    band_scope = "group" if "group" in row["local_staff_band"].lower() else "city"
    meal_scope = "site" if row["canteen"] == "reported_at_site" else "unspecified"
    exec_url = row["executive_and_address_source"]
    people = with_last_names([row["public_executive"]])
    for field, value, scope, url in (
        ("city_staff_band", row["local_staff_band"], band_scope, row["local_source"]),
        ("listed_address", row["listed_address"], "group", exec_url),
        ("public_executive", plain_role(row["role"]), "group", exec_url),
        ("meal_note", row["evidence_scope"], meal_scope, row["meal_source"]),
    ):
        if not value:
            continue
        Evidence.objects.get_or_create(
            site=site,
            field=field,
            value=value,
            scope=scope,
            source_url=hide_page(url, people, company.name),  # Evidence is copied into runs.
            defaults={"confidence": Evidence.Confidence.REPORTED, "checked_on": checked},
        )
    if row["public_executive"]:
        add_contact(company, row["public_executive"], row["role"], exec_url, checked)
    return ("created" if created else "existing"), changes, kept


@transaction.atomic
def import_sites(path: Path, search_city: str | None = None, update: bool = False) -> str:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if missing := SITE_COLUMNS - set(reader.fieldnames or []):
            raise ImportProblem(f"Missing columns: {', '.join(sorted(missing))}")
        # Only the listed columns are kept, so review answers in the file never reach the CRM.
        rows = [{name: (row[name] or "").strip() for name in SITE_COLUMNS} for row in reader]

    seen, counts, changed, kept = {}, {"created": 0, "existing": 0}, [], []
    before = Evidence.objects.count()
    for row in rows:
        site_id = row["site_id"]
        if site_id in seen:
            if seen[site_id] != row:
                raise ImportProblem(f"{site_id} appears twice with different content.")
            continue
        seen[site_id] = row
        try:
            status, changes, kept_here = _import_site(row, search_city, update)
        except ValidationError as error:
            raise ImportProblem(f"{site_id}: {_explain(error)}") from error
        except (ImportProblem, ValueError) as error:
            raise ImportProblem(f"{site_id}: {error}") from error
        counts[status] += 1
        if kept_here:
            kept.append(f"{site_id} ({', '.join(kept_here)})")
        if changes:
            changed.append(f"{site_id} ({', '.join(changes)})")
    if changed and not update:
        raise ImportProblem(
            f"File differs from the CRM for {'; '.join(changed)}. Nothing was imported. "
            "Use --update to accept the file."
        )
    notice = f" Kept CRM values that differ from the file: {'; '.join(kept)}." if kept else ""
    return (
        f"Sites: {counts['created']} created, {counts['existing']} already present, "
        f"{len(changed)} updated. New evidence records: {Evidence.objects.count() - before}."
        f"{notice}"
    )


# --- synthetic development rows ------------------------------------------------------------


def _read_development_rows(path: Path) -> dict[str, list[dict]]:
    """Validate the rows and group copies of the same site. Missing facts become None."""
    # Only "rows" is read. The expected answers in the file are for the tests.
    grouped: dict[str, list[dict]] = {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise ImportProblem("The file needs a list called rows.")
    for raw in data["rows"]:
        site_id = raw["site_id"]
        staff, agency = raw.get("site_staff"), raw.get("agency_listing_for_client")
        if raw.get("synthetic") is not True:
            raise ImportProblem(f"{site_id}: not labelled as synthetic")
        if staff is not None and (type(staff) is not int or staff < 0):
            raise ImportProblem(f"{site_id}: site_staff must be a whole number or null")
        if agency is not None and type(agency) is not bool:
            raise ImportProblem(f"{site_id}: agency_listing_for_client must be true or false")
        copies = grouped.setdefault(site_id, [])
        if copies and copies[0]["company_id"] != raw["company_id"]:
            raise ImportProblem(f"{site_id}: belongs to two different companies")
        copies.append({"company_id": raw["company_id"], "staff": staff, "agency": agency})
    return grouped


def _agreed(values: set):
    """The one known value, or None when nothing is known or the copies disagree."""
    known = values - {None}
    return next(iter(known)) if len(known) == 1 else None


@transaction.atomic
def import_development(path: Path, campaign: Campaign) -> str:
    grouped = _read_development_rows(path)
    created = 0
    for site_id, copies in grouped.items():
        staff = {copy["staff"] for copy in copies}
        try:
            company, _ = Company.objects.get_or_create(
                data_class=DataClass.SYNTHETIC,
                company_id=copies[0]["company_id"],
                defaults={"name": f"Synthetic company {copies[0]['company_id']}"},
            )
            values = {
                "company": company,
                "search_city": campaign.city,
                "agency_listing": _agreed({copy["agency"] for copy in copies}),
                "site_staff": _agreed(staff),
            }
            site, new = Site.objects.get_or_create(
                data_class=DataClass.SYNTHETIC, site_id=site_id, defaults=values
            )
            if differs := [name for name, value in values.items() if getattr(site, name) != value]:
                raise ImportProblem(
                    f"{site_id}: differs from the CRM ({', '.join(differs)}). "
                    "Nothing was imported. Use a clean database for a different test set."
                )
            created += new
            for number in staff - {None}:
                Evidence.objects.get_or_create(
                    site=site,
                    field=Evidence.Field.SITE_STAFF,
                    value=str(number),
                    scope=Evidence.Scope.SITE,
                    source_url="",
                    defaults={
                        "confidence": Evidence.Confidence.VERIFIED,
                        "checked_on": date.today(),
                        "excerpt": f"Synthetic row from {path.name}",
                    },
                )
        except ValidationError as error:
            raise ImportProblem(f"{site_id}: {_explain(error)}") from error
    duplicates = sum(len(copies) - 1 for copies in grouped.values())
    return (
        f"Synthetic sites: {created} created, {len(grouped) - created} already present, "
        f"{duplicates} duplicate rows merged."
    )
