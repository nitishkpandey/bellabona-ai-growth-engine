"""Bring a hand-selected list of employers into the same audit as discovered ones.

The list is chosen by a person. Everything after that uses the shared, automatic path. Nothing
here is verified: selection reasons are never stored as facts about an employer.
"""

import csv
import hashlib
import re
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path

from django.db import transaction
from django.utils.text import slugify

from crm.coverage import same_place
from crm.models import Campaign, DataClass, Evidence, Site
from discovery.models import Candidate, DiscoveryRun
from engines.lead_engine.deduplication import address_key, distance_m, same_company
from engines.lead_engine.discovery import (
    city_centre,
    company_for,
    coverage_problem,
    save_candidates,
    seed_names,
)
from integrations.search import openstreetmap as osm

REQUIRED = ("company", "industry", "website", "address", "city", "address_source")
MUST_AGREE = ("website", "industry", "postal_code")  # Between repeated rows.
Status = Candidate.Status


class TargetProblem(Exception):
    """The list cannot be used as it is."""


def read_targets(path: Path) -> list[dict]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise TargetProblem(f"Cannot read {path.name}: {type(error).__name__}") from error


def _place(address: str) -> str:
    """Normalised, but "1/2", "1 2" and "12" stay three different house numbers."""
    text = re.sub(r"[–—]", "-", unicodedata.normalize("NFKC", address).casefold())
    text = re.sub(r"stra(ß|ss)e\b|str\.", "str", text)
    text = re.sub(r"(?<=\d)[^\w/+-]+(?=\d)", "_", text)
    return re.sub(r"[^\w/+-]+", "", text)


def _identity(company: str, city: str, address: str) -> tuple[str, str, str]:
    """Complete and never shortened, unlike the readable identifier."""
    company, city = (
        " ".join(unicodedata.normalize("NFKC", v).casefold().split()) for v in (company, city)
    )
    return company, city, _place(address)


def _identify(rows: dict[tuple, dict]) -> dict[tuple, str]:
    """One identifier per place. A known place keeps its own, and no place gets another's."""
    known = {}
    sites = Site.objects.filter(data_class=DataClass.RESEARCH, site_id__startswith="target-")
    for site in sites.select_related("company"):
        known.setdefault(_identity(site.company.name, site.city, site.address), site.site_id)
    claimed = set(sites.values_list("site_id", flat=True))
    # The CRM decides, because a person may have corrected an address there.
    for c in Candidate.objects.filter(candidate_id__startswith="target-"):
        if c.candidate_id not in claimed:
            known.setdefault(_identity(c.name, c.city, c.address), c.candidate_id)
            claimed.add(c.candidate_id)
    short = {}
    for key, row in rows.items():
        name, place = slugify(row["company"])[:27], slugify(row["address"])[:24]
        short[key] = f"target-{name.strip('-')}-{place.strip('-')}"
    new = Counter(short[key] for key in rows if key not in known)
    ids = {}
    for key in rows:
        ids[key] = known.get(key, short[key])
        if key not in known and (short[key] in claimed or new[short[key]] > 1):
            ids[key] = (
                ids[key][:49].strip("-")
                + "-"
                + hashlib.sha256("\n".join(key).encode()).hexdigest()[:10]
            )
    return ids


def _distinct(rows: list[dict]) -> dict[tuple, dict]:
    """Repeated rows count once. Rows that repeat a place but disagree about it are refused."""
    distinct, first = {}, {}
    for number, row in enumerate(rows, start=1):
        key = _identity(row["company"], row["city"], row["address"])
        kept = distinct.setdefault(key, row)
        first.setdefault(key, number)
        for name in MUST_AGREE:
            if (row.get(name) or "").strip() != (kept.get(name) or "").strip():
                raise TargetProblem(f"Row {number} repeats row {first[key]} with another {name}")
    return distinct


def _candidate(row: dict, candidate_id: str, run: DiscoveryRun) -> Candidate:
    return Candidate(
        candidate_id=candidate_id,
        run=run,
        campaign=run.campaign,
        search_city=run.city,
        name=row["company"].strip(),
        industry=row["industry"].strip(),
        office_type="selected by hand",
        address=" ".join(row["address"].split()),
        city=row["city"].strip(),
        website=row["website"].strip(),
    )


def _status(item: Candidate, kept: list[Candidate], known: list[str], run: DiscoveryRun) -> str:
    if item.distance_km is not None and item.distance_km > run.radius_km:
        return Status.OUTSIDE_AREA
    if any(same_company(item.name, name) for name in known):
        return Status.KNOWN
    for other in kept:
        same_address = _place(other.address) == _place(item.address)
        if same_address and same_company(other.name, item.name):
            item.match_of = other.candidate_id
            return Status.DUPLICATE
    return Status.EMPLOYER if same_place(item.city, run.city) else Status.NEARBY_CITY


def _is_in_reach(item: Candidate) -> bool:
    """In the city, or in a town whose distance is known to be within the radius."""
    nearby = item.status == Status.NEARBY_CITY and item.distance_km is not None
    return nearby or item.status == Status.EMPLOYER


@transaction.atomic
def import_targets(campaign: Campaign, rows: list[dict], extract: Path) -> DiscoveryRun:
    """Repeatable. The local map extract supplies distances. An unmapped address stays unknown."""
    for number, row in enumerate(rows, start=1):
        if missing := [name for name in REQUIRED if not (row.get(name) or "").strip()]:
            raise TargetProblem(f"Row {number} lacks: {', '.join(missing)}")
    total, distinct = len(rows), _distinct(rows)
    ids, rows = _identify(distinct), list(distinct.values())
    source = osm.read_source(extract)
    centre = city_centre(list(osm.read_places(extract)), campaign.city)
    problem = coverage_problem(campaign, source, centre)
    if problem or centre is None:
        raise TargetProblem(problem)
    keys = [address_key(row["address"]) for row in rows]
    codes = [(row.get("postal_code") or "").strip() for row in rows]
    # Some mapped addresses have no postcode. Then the town must agree.
    towns = [f"@{row['city'].strip().casefold()}" for row in rows]
    wanted = {k + c for k, c in zip(keys, codes, strict=True) if c}
    points = osm.locate(extract, wanted | {k + t for k, t in zip(keys, towns, strict=True)})
    run = DiscoveryRun.objects.create(
        campaign=campaign,
        city=campaign.city,
        region=campaign.region,
        radius_km=campaign.radius_km,
        source={**source, "selection": "Employers selected by hand, distances from this extract"},
    )
    kept, items = [], []
    known = seed_names(campaign.city)
    for identity, row, key, code, town in zip(distinct, rows, keys, codes, towns, strict=True):
        item = _candidate(row, ids[identity], run)
        if point := points.get(key + code) or points.get(key + town):
            item.lat, item.lon = point
            item.distance_km = round(distance_m(centre, point) / 1000, 2)
        items.append(item)
    # Known places first, then the fullest name, so the order of the rows decides nothing.
    saved = set(Site.objects.filter(site_id__in=ids.values()).values_list("site_id", flat=True))
    pairs = zip(items, rows, strict=True)
    for item, row in sorted(
        pairs, key=lambda p: (p[0].candidate_id not in saved, -len(p[0].name), p[0].candidate_id)
    ):
        item.status = _status(item, kept, known, run)
        if _is_in_reach(item):
            kept.append(item)
            _promote(item, row, run)
    save_candidates(items)
    run.counts = {
        "rows": total,
        "repeated_rows": total - len(rows),
        "by_status": dict(Counter(str(i.status) for i in items)),
    }
    chosen = [item.candidate_id for item in items if _is_in_reach(item)]
    run.sample = {"seed": None, "population": len(rows), "ids": chosen, "shortfall": 0}
    run.save()
    return run


def _promote(item: Candidate, row: dict, run: DiscoveryRun) -> None:
    site = Site.objects.filter(data_class=DataClass.RESEARCH, site_id=item.candidate_id).first()
    site = site or Site.objects.create(
        data_class=DataClass.RESEARCH,
        site_id=item.candidate_id,
        company=company_for(item, "Assigned by the researcher"),
        city=item.city,
        search_city=run.city,
        address=item.address,
        agency_listing=False,
    )
    Evidence.objects.get_or_create(
        site=site,
        field=Evidence.Field.ADDRESS,
        value=item.address,
        scope=Evidence.Scope.SITE,
        source_url=row["address_source"].strip(),
        defaults={
            "confidence": Evidence.Confidence.REPORTED,
            "checked_on": date.today(),
            "excerpt": item.address,
        },
    )
