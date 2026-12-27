"""Discover, de-duplicate and sample employers for the selected campaign."""

import json
import random
import re
from collections import Counter
from datetime import date
from pathlib import Path

from django.db import transaction
from django.utils.text import slugify

from crm.coverage import same_place
from crm.models import Campaign, Company, DataClass, Evidence, Site

from .matching import SAME_SPOT_M, address_key, distance_m, same_company, similar_name, split_name
from .models import Candidate, DiscoveryRun
from .osm import RawPlace, read_places, read_source, region_slug

TYPES = json.loads((Path(__file__).parent / "office_types.json").read_text(encoding="utf-8"))
AGENCY_NAME = re.compile(r"personal|zeitarbeit|staffing|recruit", re.I)
Status = Candidate.Status


def city_centre(places: list[RawPlace], city: str) -> tuple[float, float] | None:
    for kind in ("city", "town", "village"):
        for place in places:
            named = place.tags.get("place") == kind and place.tags.get("name", "")
            if named and same_place(named, city) and place.lat is not None:
                return place.lat, place.lon
    return None


def _candidate(place: RawPlace, run: DiscoveryRun) -> Candidate:
    tags = place.tags
    kind = tags.get("office") or "works"
    street = " ".join(f"{tags.get('addr:street', '')} {tags.get('addr:housenumber', '')}".split())
    return Candidate(
        candidate_id=f"osm-{place.ref}",
        run=run,
        name=" ".join(tags["name"].split())[:200],
        industry=TYPES["industries"].get(kind, ""),
        office_type=kind[:80],
        address=street[:300],
        city=tags.get("addr:city", "").strip()[:120],
        lat=place.lat,
        lon=place.lon,
        website=(tags.get("website") or tags.get("contact:website") or "")[:500],
    )


def _first_status(item: Candidate, run: DiscoveryRun, centre: tuple[float, float]) -> str:
    """Everything that can be decided without looking at other rows."""
    if item.lat is not None:
        item.distance_km = round(distance_m(centre, (item.lat, item.lon)) / 1000, 2)
        if item.distance_km > run.radius_km:
            return Status.OUTSIDE_AREA
    if item.office_type in TYPES["agencies"]:
        return Status.AGENCY
    if item.office_type not in TYPES["industries"]:
        return Status.NON_TARGET
    if item.lat is None or not item.city or not item.address:
        return Status.UNRESOLVED
    if not same_place(item.city, run.city):
        return Status.NEARBY_CITY
    return Status.EMPLOYER


def _same_spot(a: Candidate, b: Candidate) -> bool:
    near = distance_m((a.lat, a.lon), (b.lat, b.lon)) <= SAME_SPOT_M
    return near or address_key(a.address) == address_key(b.address)


def _match(items: list[Candidate], run: DiscoveryRun) -> list[Candidate]:
    """Mark known sites, duplicates and uncertain matches. Return the distinct sites."""
    known = Site.objects.filter(data_class=DataClass.RESEARCH, search_city=run.city)
    known = list(known.exclude(site_id__startswith="osm-").select_related("company"))
    kept: list[Candidate] = []
    for item in items:
        site = next(
            (
                s
                for s in known
                if same_company(s.company.name, item.name)
                and address_key(s.address) == address_key(item.address)
            ),
            None,
        )
        if site:
            item.status, item.match_of = Status.KNOWN, site.site_id
            continue
        here = [other for other in kept if _same_spot(item, other)]
        for test, status in (
            (same_company, Status.DUPLICATE),
            (similar_name, Status.MATCH_REVIEW),
        ):
            if twin := next((o for o in here if test(o.name, item.name)), None):
                item.status, item.match_of = status, twin.candidate_id
                break
        else:
            kept.append(item)
    return kept


def seed_names(city: str) -> list[str]:
    """Companies researched by hand. Another office of theirs is not a newly found employer."""
    sites = Site.objects.filter(data_class=DataClass.RESEARCH, search_city=city)
    sites = sites.exclude(site_id__startswith="osm-").exclude(site_id__startswith="target-")
    return list(sites.values_list("company__name", flat=True).distinct())


def _new_employers(items: list[Candidate], city: str) -> list[list[Candidate]]:
    seeds = seed_names(city)
    groups = _employers(items)
    return [g for g in groups if not any(same_company(g[0].name, name) for name in seeds)]


def _order(item: Candidate) -> tuple[str, int]:
    ref = item.candidate_id.removeprefix("osm-")
    return ref[0], int(ref[1:])


def _employers(items: list[Candidate]) -> list[list[Candidate]]:
    """Group sites by company, whatever their order.

    A name without a legal form joins the only company of that name. If there are several, it
    stays separate, because nobody can tell which one it is.
    """
    by_name: dict[str, dict[str, list[Candidate]]] = {}
    for item in items:
        core, legal = split_name(item.name)
        by_name.setdefault(core, {}).setdefault(legal, []).append(item)
    groups = []
    for forms in by_name.values():
        if len(forms) == 2 and "" in forms:
            groups.append(sorted(sum(forms.values(), []), key=_order))
        else:
            groups += [sorted(group, key=_order) for group in forms.values()]
    return sorted(groups, key=lambda group: _order(group[0]))


def coverage_problem(campaign: Campaign, source: dict, centre) -> str:
    if region_slug(campaign.region) != source["region"]:
        return f"The extract covers {source['region']}, not {campaign.region}. Nothing was used."
    if centre is None:
        return f"{campaign.city} is not in the {source['region']} extract. Nothing was used."
    return ""


@transaction.atomic
def discover(campaign: Campaign, path: Path) -> DiscoveryRun:
    """Repeatable: a place keeps its identifier and its audit notes between runs."""
    source = read_source(path)
    places = list(read_places(path))
    centre = city_centre(places, campaign.city)
    run = DiscoveryRun.objects.create(
        campaign=campaign,
        city=campaign.city,
        region=campaign.region,
        radius_km=campaign.radius_km,
        source=source,
        coverage_warning=coverage_problem(campaign, source, centre),
    )
    if run.coverage_warning:
        return run
    rows = [p for p in places if "office" in p.tags or p.tags.get("man_made") == "works"]
    named = [p for p in rows if p.tags.get("name", "").strip()]
    items = [_candidate(p, run) for p in sorted(named, key=lambda p: (p.ref[0], int(p.ref[1:])))]
    for item in items:
        item.status = _first_status(item, run, centre)
    distinct = _match([i for i in items if i.status == Status.EMPLOYER], run)
    updated = [
        f.name
        for f in Candidate._meta.concrete_fields
        if f.name not in ("id", "candidate_id", "audit")
    ]
    Candidate.objects.bulk_create(
        items, update_conflicts=True, unique_fields=["candidate_id"], update_fields=updated
    )
    run.counts = {
        "raw_rows": len(rows),
        "unnamed": len(rows) - len(named),
        "by_status": dict(Counter(str(i.status) for i in items)),
        "distinct_sites": len(distinct),
        "distinct_employers": len(_new_employers(distinct, run.city)),
        "with_website": sum(bool(i.website) for i in distinct),
    }
    run.save()
    return run


def choose_sample(run: DiscoveryRun, *, size: int, seed: int) -> list[str]:
    """One site per employer in a target or unknown industry, drawn with a fixed seed."""
    wanted = [*run.campaign.industries, ""]
    sites = run.candidates.filter(status=Status.EMPLOYER, industry__in=wanted)
    population = [group[0].candidate_id for group in _new_employers(list(sites), run.city)]
    ids = random.Random(seed).sample(population, min(size, len(population)))  # noqa: S311
    run.sample = {
        "seed": seed,
        "population": len(population),
        "ids": ids,
        "shortfall": size - len(ids),
    }
    run.save()
    return ids


def company_for(item: Candidate, published: str = "") -> Company:
    research = Company.objects.filter(data_class=DataClass.RESEARCH)
    for company in research:
        # Only the same legal form shares a record, because its contacts are shared too.
        if split_name(company.name) == split_name(item.name):
            return company
    base = slugify(item.name)[:100] or item.candidate_id
    taken = research.filter(company_id=base).exists()
    return Company.objects.create(
        data_class=DataClass.RESEARCH,
        company_id=f"{base}-{item.candidate_id}" if taken else base,
        name=item.name,
        industry=item.industry,
        industry_as_published=published or f"OpenStreetMap office type: {item.office_type}",
    )


@transaction.atomic
def promote_sample(run: DiscoveryRun) -> list[Site]:
    """Copy the sampled places into the CRM as unverified research. Existing sites are kept."""
    sites = []
    for item in run.candidates.filter(candidate_id__in=run.sample.get("ids", [])):
        site = Site.objects.filter(
            data_class=DataClass.RESEARCH, site_id=item.candidate_id
        ).first() or Site.objects.create(
            data_class=DataClass.RESEARCH,
            site_id=item.candidate_id,
            company=company_for(item),
            city=item.city,
            search_city=run.city,
            address=item.address,
            # A mapped office is not an advert, but some agencies are tagged as plain companies.
            agency_listing=None if AGENCY_NAME.search(item.name) else False,
        )
        Evidence.objects.get_or_create(
            site=site,
            field=Evidence.Field.ADDRESS,
            value=item.address,
            scope=Evidence.Scope.SITE,
            source_url=item.source_url,
            defaults={
                "confidence": Evidence.Confidence.REPORTED,
                "checked_on": date.today(),
                "excerpt": f"OpenStreetMap address tags: {item.address}, {item.city}",
            },
        )
        sites.append(site)
    return sites
