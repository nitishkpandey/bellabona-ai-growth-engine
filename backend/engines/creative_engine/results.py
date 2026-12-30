"""Register finished ads and import their results. Nothing here touches CRM or form records."""

import csv
import hashlib
import json
import re
import tempfile
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from creative.models import CreativeVersion, PerformanceResult
from engines.creative_engine.copywriter import Creative, as_content, prepare, read_batch
from engines.creative_engine.export import (
    content_digest,
    draw_creative,
    file_digest,
    last_run,
    output_folder,
)
from engines.creative_engine.feedback import Performance

COLUMNS = (
    *("creative_id", "variant_id", "platform", "period_start", "period_end", "impressions"),
    *("clicks", "spend_eur", "leads", "qualified_leads", "source", "simulated"),
)


AGAIN = "Render the batch again. Nothing was registered."


class ResultProblem(Exception):
    """The file or batch cannot be accepted. Nothing was stored."""


def visible_content(creative: Creative, campaign: dict) -> dict:
    """Everything that makes this ad what it is, with the price filled in."""
    content = as_content(creative)
    del content["creative_id"], content["experiment"]
    return {**content, "words": prepare(creative, campaign)}


def find_changed_ads(creatives: Iterable[Creative], campaign: dict) -> list[str]:
    """IDs that already stand for a registered ad with other content."""
    known = {v.creative_id.lower(): v for v in CreativeVersion.objects.all()}
    return [
        ad.creative_id
        for ad in creatives
        if (old := known.get(ad.creative_id.lower()))
        and (old.creative_id, old.content) != (ad.creative_id, visible_content(ad, campaign))
    ]


@transaction.atomic
def register_batch(name: str, campaign: dict) -> tuple[int, int]:
    """Store every approved ad of a batch folder. Returns how many are new and how many known."""
    folder = output_folder(name)
    entries = last_run(folder)
    if not entries:
        raise ResultProblem(f"There is no batch {name} in var/creatives.")
    _, creatives = read_batch(folder / "brief.json", campaign["offer"]["cta"])
    if {ad.creative_id for ad in creatives} != set(entries):
        raise ResultProblem(f"The brief of {name} lists other ads than were rendered. {AGAIN}")
    new = known = 0
    for ad in creatives:
        entry = entries[ad.creative_id]
        if not entry["approved"]:
            continue
        files = {Path(path).name: digest for path, digest in entry["digests"].items()}
        for path, digest in entry["digests"].items():
            if not (folder / path).is_file() or file_digest(folder / path) != digest:
                raise ResultProblem(f"{ad.creative_id}: a file was changed after the checks.")
        content = visible_content(ad, campaign)
        text = json.dumps([ad.creative_id, content, files], sort_keys=True, ensure_ascii=False)
        variant = hashlib.sha256(text.encode()).hexdigest()[:16]
        old = CreativeVersion.objects.filter(creative_id__iexact=ad.creative_id).first()
        if old and old.variant_id != variant:
            raise ResultProblem(f"{ad.creative_id} already stands for another ad. Use a new ID.")
        if old:
            known += 1
            continue
        if not _shows(ad, content["words"], entry, files):
            raise ResultProblem(
                f"{ad.creative_id}: the brief, the campaign or the drawing program changed after "
                f"rendering, so the text may not match the pictures. {AGAIN}"
            )
        parent = None
        if ad.experiment:
            wanted = ad.experiment["parent_creative_id"]
            parent = CreativeVersion.objects.filter(creative_id=wanted).first()
            if parent is None:
                raise ResultProblem(f"{ad.creative_id}: the parent {wanted} is unknown.")
            variable = ad.experiment["changed_variable"]
            if variable == "campaign":  # The price can stand in any text, so compare the brief.
                brief = {k for k in content if k != "words" and content[k] != parent.content.get(k)}
                single = brief <= {"cta"}
            else:
                single = _changed_fields(parent.content, content) == {variable}
            if not single:
                raise ResultProblem(f"{ad.creative_id}: more or less than one thing was changed.")
            # Not every picture shows the price, so a renewed ad may look the same as before.
            if variable != "campaign" and set(files.values()) == set(parent.files.values()):
                raise ResultProblem(f"{ad.creative_id} looks exactly like {wanted}.")
        CreativeVersion(
            creative_id=ad.creative_id,
            variant_id=variant,
            **{key: content[key] for key in ("story", "persona", "format", "platform")},
            content=content,
            files=files,
            parent=parent,
            experiment=ad.experiment,
            replaces=CreativeVersion.objects.filter(creative_id=ad.replaces).first(),
        ).save()
        new += 1
    return new, known


def _shows(ad: Creative, words: dict, entry: dict, files: dict[str, str]) -> bool:
    """Whether the finished files were made from exactly this content."""
    if "content_digest" in entry:
        return entry["content_digest"] == content_digest(ad, words)
    # Batches from before this checksum: compare the labels, then draw again and compare the files.
    labels = ("story", "persona", "angle", "hook", "format", "platform", "cta")
    if any(entry.get(name) != getattr(ad, name) for name in labels):
        return False
    with tempfile.TemporaryDirectory() as place:
        drawn, _, _ = draw_creative(ad, words, Path(place) / "again")
        return {path.name: file_digest(path) for path in drawn} == files


def _changed_fields(one: dict, other: dict) -> set[str]:
    """Which settings differ. Finished texts count too, for example after a new price."""
    pairs = ((one, other), (one["words"], other["words"]))
    return {k for a, b in pairs for k in a.keys() | b.keys() if a.get(k) != b.get(k)} - {"words"}


def _count(row: dict, name: str) -> int | None:
    text = row[name].strip()
    if not text and name != "impressions":
        return None
    if not re.fullmatch(r"[0-9]{1,9}", text):
        raise ResultProblem(f"{name} must be a whole number from zero, not '{text}'")
    return int(text)


def _cents(text: str) -> int | None:
    if not text.strip():
        return None
    if not re.fullmatch(r"[0-9]{1,7}(\.[0-9]{1,2})?", text.strip()):
        raise ResultProblem(f"spend_eur must look like 123.45, not '{text}'")
    return int(Decimal(text.strip()) * 100)


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError as error:
        raise ResultProblem(f"'{text}' is not a date like 2027-01-31") from error


def _read_row(row: dict, source: str | None, known: dict) -> PerformanceResult:
    version = known.get(row["creative_id"].strip())
    if version is None:
        raise ResultProblem(f"unknown creative_id '{row['creative_id']}'")
    if row["variant_id"].strip() != version.variant_id:
        raise ResultProblem(f"the variant_id does not belong to {version.creative_id}")
    if row["platform"].strip() != version.platform:
        raise ResultProblem(f"{version.creative_id} was made for {version.platform}")
    if row["simulated"].strip() not in ("yes", "no"):
        raise ResultProblem("simulated must be yes or no")
    result = PerformanceResult(
        version=version,
        source=source or row["source"].strip(),
        simulated=row["simulated"].strip() == "yes",
        period_start=_day(row["period_start"]),
        period_end=_day(row["period_end"]),
        impressions=_count(row, "impressions"),
        clicks=_count(row, "clicks"),
        spend_cents=_cents(row["spend_eur"]),
        leads=_count(row, "leads"),
        qualified_leads=_count(row, "qualified_leads"),
    )
    if result.period_start > result.period_end:
        raise ResultProblem("the period ends before it starts")
    if not result.simulated and result.period_end > timezone.localdate():
        raise ResultProblem("a real result cannot lie in the future")
    funnel = [("impressions", result.impressions), ("clicks", result.clicks)]
    funnel += [("leads", result.leads), ("qualified_leads", result.qualified_leads)]
    for (wide, more), (narrow, less) in zip(funnel, funnel[1:], strict=False):
        if less is not None and (more is None or less > more):
            raise ResultProblem(f"{less} {narrow} cannot come from {more} {wide}")
    return result


FACTS = (
    *("simulated", "impressions", "clicks", "spend_cents", "leads", "qualified_leads"),
    *("period_start", "period_end"),
)


@transaction.atomic
def import_results(path: Path, source: str | None = None) -> tuple[int, int]:
    """Store a CSV completely or not at all. The same file again adds nothing.

    A source is one named set of numbers. Changed numbers need a new source name.
    """
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if tuple(reader.fieldnames or ()) != COLUMNS:
                raise ResultProblem(f"The columns must be: {', '.join(COLUMNS)}")
            rows = list(reader)
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise ResultProblem(f"{path.name} is not a readable CSV file.") from error
    if not rows:
        raise ResultProblem(f"{path.name} holds no results.")
    known = {version.creative_id: version for version in CreativeVersion.objects.all()}
    new = same = 0
    for number, row in enumerate(rows, 2):
        try:
            if None in row or None in row.values():
                raise ResultProblem("wrong number of cells")
            result = _read_row(row, source, known)
            stored = PerformanceResult.objects.filter(source=result.source)
            if stored.exclude(simulated=result.simulated).exists():
                raise ResultProblem("one source cannot mix simulated and real results")
            if not result.simulated and not result.version.is_released:
                raise ResultProblem(f"{result.version.creative_id} was never released by a person")
            old = stored.filter(
                version=result.version,
                period_start__lte=result.period_end,
                period_end__gte=result.period_start,
            ).first()
            if old is None:
                result.save()
                new += 1
            elif all(getattr(old, name) == getattr(result, name) for name in FACTS):
                same += 1
            else:
                raise ResultProblem(
                    f"{result.source} already has other numbers for this ad and time. "
                    "Stored results stay as they are, use a new --source name"
                )
        except (ResultProblem, ValidationError) as error:
            text = "; ".join(error.messages) if isinstance(error, ValidationError) else str(error)
            raise ResultProblem(f"Line {number}: {text}. Nothing was imported.") from error
    return new, same


def _origin(version: CreativeVersion) -> str:
    """The ad that this one only renews, or nothing."""
    first = version
    while first.parent and first.experiment["changed_variable"] == "campaign":
        first = first.parent
    return "" if first is version else first.creative_id


def load_performance(source: str) -> tuple[list[Performance], bool]:
    """Totals for each ad in one source, and whether they are simulated."""
    by_version = defaultdict(list)
    results = list(
        PerformanceResult.objects.filter(source=source).select_related("version__parent")
    )
    for result in results:
        by_version[result.version].append(result)
    if not by_version:
        raise ResultProblem(f"There are no results from the source {source}.")

    def total(rows: list[PerformanceResult], name: str) -> int | None:
        values = [getattr(row, name) for row in rows]
        return None if None in values else sum(values)

    ads = [
        Performance(
            creative_id=version.creative_id,
            variant_id=version.variant_id,
            story=version.story,
            persona=version.persona,
            format=version.format,
            platform=version.platform,
            language=version.language,
            periods=tuple((str(r.period_start), str(r.period_end)) for r in rows),
            impressions=sum(row.impressions for row in rows),
            clicks=total(rows, "clicks"),
            spend_cents=total(rows, "spend_cents"),
            leads=total(rows, "leads"),
            qualified_leads=total(rows, "qualified_leads"),
            # A renewed ad is a fresh start, not a test against the ad with the old price.
            parent=""
            if version.parent is None or version.experiment["changed_variable"] == "campaign"
            else version.parent.creative_id,
            changed=version.experiment.get("changed_variable", ""),
            origin=_origin(version),
        )
        for version, rows in by_version.items()
    ]
    return ads, results[0].simulated
