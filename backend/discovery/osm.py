"""Read employers from a local OpenStreetMap extract, and fetch that extract once if asked."""

import hashlib
import json
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import osmium
from osmium.replication.server import ReplicationServer

from engines.lead_engine.deduplication import address_key

SOURCE_FIELDS = {"provider", "region", "url", "licence", "attribution", "data_date"}
SOURCE_FIELDS |= {"retrieved_at", "acquisition"}


class SourceProblem(Exception):
    """The extract cannot be used as it is."""


@dataclass(frozen=True)
class RawPlace:
    ref: str  # For example n123. OpenStreetMap keeps this number stable.
    lat: float | None
    lon: float | None
    tags: dict[str, str]


def _location(item) -> tuple[float, float] | None:
    if item.is_node():
        return item.location.lat, item.location.lon
    if item.is_way():
        points = [n.location for n in item.nodes if n.location.valid()]
        if points:
            return (
                sum(p.lat for p in points) / len(points),
                sum(p.lon for p in points) / len(points),
            )
    return None


def read_places(path: Path) -> Iterator[RawPlace]:
    """Offices, factories and town centres. Multi-part relations have no location."""
    wanted = osmium.filter.KeyFilter("office", "man_made", "place")
    try:
        for item in osmium.FileProcessor(str(path)).with_locations().with_filter(wanted):
            tags = {tag.k: tag.v for tag in item.tags}
            if "office" in tags or tags.get("man_made") == "works" or "place" in tags:
                lat, lon = _location(item) or (None, None)
                yield RawPlace(f"{item.type_str()}{item.id}", lat, lon, tags)
    except RuntimeError as error:
        raise SourceProblem(f"{path.name} cannot be read: {error}") from error


def locate(path: Path, wanted: set[str]) -> dict[str, tuple[float, float]]:
    """Coordinates of published addresses, from the local extract and not from a web service."""
    found = {}
    streets = osmium.filter.KeyFilter("addr:housenumber")
    for item in osmium.FileProcessor(str(path)).with_locations().with_filter(streets):
        tags = item.tags
        key = address_key(f"{tags.get('addr:street', '')} {tags['addr:housenumber']}")
        key += tags.get("addr:postcode") or f"@{tags.get('addr:city', '').casefold()}"
        if key in wanted and key not in found and (point := _location(item)):
            found[key] = point
    return found


def _record_path(path: Path) -> Path:
    return path.with_name(path.name + ".source.json")


def read_source(path: Path) -> dict:
    """An extract without its origin, licence and date is not accepted."""
    record = _record_path(path)
    if not path.exists() or not record.exists():
        raise SourceProblem(f"{path.name}: the extract or its source record is missing.")
    try:
        source = json.loads(record.read_text(encoding="utf-8"))
    except ValueError as error:
        raise SourceProblem(f"{record.name} is not readable JSON.") from error
    if not isinstance(source, dict):
        raise SourceProblem(f"{record.name} must hold one JSON object.")
    if missing := SOURCE_FIELDS - {name for name, value in source.items() if value}:
        raise SourceProblem(f"{record.name} lacks: {', '.join(sorted(missing))}")
    return source


def region_slug(name: str) -> str:
    for old, new in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), (" ", "-")):
        name = name.lower().replace(old, new)
    return name


def fetch_extract(page_url: str, folder: Path) -> Path:
    """Download the campaign's regional extract once. An existing file is always reused.

    PyOsmium's own client is used because Geofabrik's robots.txt permits it for these files.
    """
    region = page_url.rsplit("/", 1)[-1].removesuffix(".html")
    target = folder / f"{region}.osm.pbf"
    if target.exists():
        return target
    if not page_url.startswith("https://download.geofabrik.de/") or not page_url.endswith(".html"):
        raise SourceProblem("The campaign's regional extract is not a Geofabrik page.")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    server = ReplicationServer("https://download.geofabrik.de")
    server.set_request_parameter("timeout", 60)
    server.set_request_parameter("stream", True)
    partial = folder / f"{region}.part.osm.pbf"  # PyOsmium tells the format from the ending.
    latest = page_url.removesuffix(".html") + "-latest.osm.pbf"
    try:
        with server.open_url(server.make_request(latest)) as reply:
            reply.raise_for_status()
            url, modified = reply.url, reply.headers.get("Last-Modified", "")
            with partial.open("wb") as handle:
                shutil.copyfileobj(reply.raw, handle)
        with server.open_url(server.make_request(url + ".md5")) as reply:
            reply.raise_for_status()
            expected = reply.text.split()[0]
        with partial.open("rb") as handle:
            actual = hashlib.file_digest(handle, "md5").hexdigest()
        if actual != expected:
            raise SourceProblem("The downloaded extract is damaged (checksum differs).")
        write_source(partial, target, region, url, modified, "downloaded by this command")
    finally:
        partial.unlink(missing_ok=True)  # Already renamed if everything worked.
    return target


def _data_date(path: Path) -> str:
    try:
        header = osmium.io.Reader(str(path), osmium.osm.osm_entity_bits.NOTHING).header()
    except RuntimeError as error:
        raise SourceProblem(f"The extract cannot be read: {error}") from error
    return header.get("osmosis_replication_timestamp")


def write_source(
    partial: Path, target: Path, region: str, url: str, modified: str, how: str
) -> None:
    with partial.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    source = {
        "provider": "Geofabrik GmbH, OpenStreetMap extract",
        "region": region,
        "url": url,
        "licence": "ODbL 1.0, https://www.openstreetmap.org/copyright",
        "attribution": "© OpenStreetMap contributors",
        "data_date": _data_date(partial) or modified,
        "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "acquisition": how,
        "sha256": digest,
        "access_decision": "Public free download. robots.txt allows the pyosmium client.",
        "limitations": "Volunteer data: incomplete, no staff numbers, may be out of date.",
    }
    _record_path(target).write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n")
    partial.rename(target)
