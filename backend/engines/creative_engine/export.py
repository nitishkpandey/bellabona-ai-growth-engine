"""Turn a brief into a folder with approved ads, rejected ads, an index and a contact sheet."""

import csv
import hashlib
import json
import math
import re
import shutil
import tempfile
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
from django.conf import settings
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from PIL import Image

from creative.models import CreativeVersion
from engines.creative_engine.draw import MissingAsset, Page
from engines.creative_engine.templates.around import AROUND
from engines.creative_engine.templates.office import OFFICE
from engines.creative_engine.templates.shared import LAYOUTS as FIRST
from engines.creative_engine.templates.shared import Film, Sheet
from inbound.models import identifier

from .copywriter import (
    LANGUAGES,
    BriefProblem,
    Creative,
    as_content,
    check_copy,
    check_spelling,
    find_duplicates,
    load_settings,
    prepare,
    read_batch,
    texts_without_source,
)
from .quality import (
    check_film,
    check_index,
    check_message,
    check_page,
    check_picture,
    measure,
)
from .renderers import carousel, static, video

LAYOUTS = {**FIRST, **OFFICE, **AROUND}
INDEX_FILES = re.compile(
    r"index\.(html|json|csv)|contact_sheet(-[1-9]\d*)?\.png|overview\.png|quality_report\.json|brief\.json"
)
PER_SHEET = 6
INDEX_FIELDS = {"batch", "campaign", "note", "human_review", "creatives"}
MEDIA = re.compile(r"static\.png|slide-[1-9]\d*\.png|video\.mp4")
NOTES = {load_settings("gallery", language)["note"] for language in LANGUAGES}
CSV_FIELDS = [
    *("creative_id", "story", "persona", "angle", "hook", "format", "platform", "cta", "files"),
    *("automatic_check", "human_review", "texts_to_check", "tracking_parameter"),
]


@dataclass(frozen=True)
class Result:
    folder: Path
    entries: list[dict]
    seconds: float


def output_folder(name: str) -> Path:
    """Only a named folder directly below var/creatives."""
    root = (settings.VAR_DIR / "creatives").resolve()
    folder = root / name
    if not name or Path(name).name != name or name.startswith(".") or folder.is_symlink():
        raise BriefProblem("The output must be a simple folder name. It is made in var/creatives.")
    return folder


def _own_files(entry: dict) -> set[str]:
    """The files an index entry lists. Anything the studio would not write is an error."""
    key, files = entry["creative_id"], entry["files"]
    folder = f"{'approved' if entry['approved'] else 'rejected'}/{key}"
    identifier(key)
    if set(entry["digests"]) != set(files):
        raise ValueError("files and digests differ")
    for name in files:
        place, _, file = name.rpartition("/")
        if place != folder or not MEDIA.fullmatch(file):
            raise ValueError(f"unexpected file {name}")
    return set(files)


def last_run(folder: Path) -> dict[str, dict]:
    """Entries of the batch in this folder. Refuses a folder holding anything else.

    Missing or damaged files of the batch are fine, they are rendered again.
    """
    if not folder.exists():
        return {}
    if not folder.is_dir():
        raise BriefProblem(f"{folder.name} is a file, not a folder.")
    found = [path for path in folder.rglob("*") if path.is_symlink() or path.name != ".DS_Store"]
    if not found:
        return {}
    refused = f"The folder {folder.name} holds other files, so it is not replaced"
    index = folder / "index.json"
    if any(path.is_symlink() for path in found) or not index.is_file():
        raise BriefProblem(f"{refused}.")
    try:
        data = json.loads(index.read_text(encoding="utf-8"))
        if set(data) != INDEX_FIELDS or data["note"] not in NOTES:
            raise ValueError("not an index of this studio")
        entries = {entry["creative_id"]: entry for entry in data["creatives"]}
        files = set().union(*(_own_files(entry) for entry in entries.values()))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ValidationError) as error:
        raise BriefProblem(f"{refused}: its index.json is not from this command.") from error
    folders = {"approved", "rejected"}
    folders |= {f"{place}/{key}" for place in folders for key in entries}
    for path in found:
        name = path.relative_to(folder).as_posix()
        if path.is_dir() and name in folders:
            continue
        if path.is_dir() or not (name in files or INDEX_FILES.fullmatch(name)):
            raise BriefProblem(f"{refused}: {name}")
    return entries


def _install(work: Path, folder: Path) -> None:
    """Swap in the new batch. The old one is deleted only after the new one is in place."""
    kept = work.with_name(f"{work.name}-previous")
    if folder.exists():
        folder.rename(kept)
    try:
        last_run(kept)  # Again, because a file may have been added while rendering.
        work.rename(folder)
    except BaseException as error:
        if kept.exists():
            try:
                kept.rename(folder)
            except OSError:
                raise BriefProblem(f"The swap failed. The last batch is kept in {kept}") from error
        raise
    shutil.rmtree(kept, ignore_errors=True)


def _content(creative: Creative, words: dict) -> bytes:
    return json.dumps([as_content(creative), words], sort_keys=True, ensure_ascii=False).encode()


def content_digest(creative: Creative, words: dict) -> str:
    """Stands for everything an ad was made from, so a later change of its brief is noticed."""
    return hashlib.sha256(_content(creative, words)).hexdigest()


def _fingerprint(creative: Creative, words: dict) -> str:
    """Changes whenever the brief, the campaign, the settings, a font or the program changes."""
    code = ("*.py", "renderers/*.py", "templates/*.py")
    parts = [_content(creative, words)]
    for folder in (Path(__file__).parent, settings.BASE_DIR / "creative"):
        for pattern in (*code, "settings/*.json", "assets/*.ttf"):
            parts += [path.read_bytes() for path in sorted(folder.glob(pattern))]
    return hashlib.sha256(b"\0".join(parts)).hexdigest()[:16]


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_file(version: CreativeVersion, name: str) -> Path | None:
    """A finished file of a registered ad, only if it is still exactly what was registered."""
    if name not in version.files:
        return None
    batches = (settings.VAR_DIR / "creatives").glob(f"*/approved/{version.creative_id}")
    found = (folder / name for folder in batches if (folder / name).is_file())
    return next((path for path in found if file_digest(path) == version.files[name]), None)


def draw_creative(
    creative: Creative, words: dict, folder: Path
) -> tuple[list[Path], list[str], dict]:
    """Write the files of one ad. Returns them, everything that is wrong, and measured values."""
    formats, brand = load_settings("formats"), load_settings("brand")
    wanted = formats["platforms"][creative.platform][creative.format]
    size = (wanted["size"][0], wanted["size"][1])
    sheet = Sheet(size, tuple(wanted["safe"]), brand["themes"][creative.theme])
    drawn = LAYOUTS[creative.layout][creative.format](sheet, words)
    folder.mkdir(parents=True)
    if isinstance(drawn, Film):
        pages, files = drawn.stills, video.save(drawn, folder, size, formats["video"]["fps"])
        problems = check_film(files[0], size, drawn.seconds, formats["video"])
    else:
        single = isinstance(drawn, Page)
        pages = [drawn] if single else drawn
        files = static.save(drawn, folder) if single else carousel.save(drawn, folder)
        problems = [problem for path in files for problem in check_picture(path, size)]
    for page in pages:
        problems += check_page(page, sheet.safe)
    problems += check_message(pages, words)
    measured = {"size": list(size), **measure(pages)}
    if isinstance(drawn, Film):
        measured |= {
            "seconds": drawn.seconds,
            "frames": round(drawn.seconds * formats["video"]["fps"]),
        }
    return files, list(dict.fromkeys(problems)), measured


def _reuse(old: Path, entry: dict | None, fingerprint: str, target: Path) -> bool:
    """Copy an approved ad from the last run if nothing changed and the files are intact."""
    if not entry or not entry["approved"] or entry["fingerprint"] != fingerprint:
        return False
    for name, digest in entry["digests"].items():
        if not (old / name).is_file() or file_digest(old / name) != digest:
            return False
    target.mkdir(parents=True)
    for name in entry["files"]:
        shutil.copyfile(old / name, target / Path(name).name)
    return True


def make_batch(
    brief: Path, output: str, campaign: dict, known_companies: set[str], reuse: str | None = None
) -> Result:
    """Render the whole brief into a new folder, then swap it in. A crash leaves the old one.

    With reuse, unchanged ads are copied from that batch, and that batch is left as it is.
    """
    started = time.monotonic()
    batch, creatives = read_batch(brief, campaign["offer"]["cta"])
    folder = output_folder(output)
    old = last_run(folder)
    source = folder
    if reuse and reuse != output:
        source = output_folder(reuse)
        old = last_run(source)
        if not old:
            raise BriefProblem(f"There is no batch {reuse} to reuse.")
    double = find_duplicates(creatives)
    work = folder.parent / f".{output}-{uuid.uuid4().hex[:8]}"
    (work / "approved").mkdir(parents=True, mode=0o700)
    try:
        entries = [
            _make(
                creative,
                campaign,
                check_copy(creative, campaign, known_companies)
                + [reason for key, reason in double.items() if key == creative.creative_id],
                work,
                source,
                old,
            )
            for creative in creatives
        ]
        if problems := check_index(work, entries):
            raise BriefProblem("; ".join(problems))
        sheets = _contact_sheet(work, entries)
        shutil.copyfile(brief, work / "brief.json")
        language = _language(creatives)
        report = _report(entries, time.monotonic() - started, language)
        _write_index(work, batch, campaign["version"], entries, report, sheets, language)
        _install(work, folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return Result(folder, entries, time.monotonic() - started)


def _language(creatives: list[Creative]) -> str:
    """The gallery speaks the language of its ads. A mixed one is in German, as the campaign is."""
    found = {creative.language for creative in creatives}
    return found.pop() if len(found) == 1 else "de"


def correct_gallery(output: str, default_cta: str) -> bool:
    """Galleries of English ads used to be in German. This writes only their page and lists again.

    The ads, their fingerprints and what was approved stay as they are.
    """
    folder = output_folder(output)
    if not last_run(folder):
        return False
    _, creatives = read_batch(folder / "brief.json", default_cta)
    language = _language(creatives)
    data = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    if data["note"] == load_settings("gallery", language)["note"]:
        return False
    report = json.loads((folder / "quality_report.json").read_text(encoding="utf-8"))
    report["not_checked_automatically"] = load_settings("gallery", language)["human_review"]
    sheets = sorted(path.name for path in folder.glob("contact_sheet*.png"))
    sheets = [name for name in ("overview.png",) if (folder / name).is_file()] + sheets
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=f".{output}-") as work:
        new = Path(work)
        _write_index(
            new, data["batch"], data["campaign"], data["creatives"], report, sheets, language
        )
        # The index last: it says whether this is done, also after an interruption.
        for path in sorted(new.iterdir(), key=lambda path: path.name == "index.json"):
            path.replace(folder / path.name)
    return True


def _make(
    creative: Creative,
    campaign: dict,
    reasons: list[str],
    work: Path,
    folder: Path,
    old: dict[str, dict],
) -> dict:
    started = time.monotonic()
    key = creative.creative_id
    measured: dict = {}
    place, files, fingerprint, reused = work / "approved" / key, [], "", False
    content = ""
    if not reasons:
        words = prepare(creative, campaign)
        fingerprint = _fingerprint(creative, words)
        content = content_digest(creative, words)
        reused = _reuse(folder, old.get(key), fingerprint, place)
        if reused:
            assert key in old  # noqa: S101 - _reuse only accepts an entry of the last run
            files = [work / name for name in old[key]["files"]]
            measured = old[key].get("measured", {})
        else:
            try:
                files, reasons, measured = draw_creative(creative, words, place)
            except MissingAsset as problem:
                reasons = [str(problem)]
        reasons += check_spelling(creative)
    if reasons and place.exists():
        moved = work / "rejected" / key
        moved.parent.mkdir(exist_ok=True)
        place.rename(moved)
        files = [moved / path.name for path in files]
    names = [path.relative_to(work).as_posix() for path in files]
    return {
        "creative_id": key,
        "story": creative.story,
        "persona": creative.persona,
        "angle": creative.angle,
        "hook": creative.hook,
        "format": creative.format,
        "platform": creative.platform,
        "cta": creative.cta,
        "approved": not reasons,
        "status": "needs review, human review open" if not reasons else "rejected",
        "automatic_check": "passed" if not reasons else "failed",
        "human_review": "open",
        "texts_to_check": texts_without_source(creative),
        "reasons": reasons,
        "files": names,
        "digests": {name: file_digest(work / name) for name in names},
        "fingerprint": fingerprint,
        "content_digest": content,
        "form_link": f"?creative_id={key}" + ("" if creative.language == "de" else "&lang=en"),
        "tracking_parameter": f"creative_id={key}",
        "measured": measured,
        "reused": reused,
        "seconds": round(time.monotonic() - started, 2),
    }


def _previews(root: Path, entry: dict) -> Iterator[Image.Image]:
    for name in entry["files"]:
        if not name.endswith(".mp4"):
            with Image.open(root / name) as picture:
                yield picture.convert("RGB")
            continue
        frames = imageio_ffmpeg.read_frames(str(root / name), pix_fmt="rgb24")
        info = next(frames)
        total = round(info["duration"] * info["fps"])
        wanted = {round(total * share) for share in (0.1, 0.3, 0.55, 0.95)}
        for number, frame in enumerate(frames):
            if number in wanted:
                yield Image.frombytes("RGB", info["size"], frame)


def _contact_sheet(root: Path, entries: list[dict]) -> list[str]:
    """One row per approved ad with all slides or four moments of a video, and one overview."""
    height, label, width = 360, 54, 2000
    shown = [entry for entry in entries if entry["approved"]]
    names, covers = [], []
    for start in range(0, len(shown), PER_SHEET):
        part = shown[start : start + PER_SHEET]
        page = Page((width, 40 + (height + label + 30) * len(part)), "#ffffff")
        top = 20
        for entry in part:
            title = ", ".join(entry[k] for k in ("creative_id", "format", "platform", "persona"))
            page.text(title, (30, top, width - 60, 40), 30, "#141414", weight=600)
            left = 30
            for number, picture in enumerate(_previews(root, entry)):
                small = picture.resize((round(picture.width * height / picture.height), height))
                page.image.paste(small, (left, top + label - 8))
                left += small.width + 14
                if number == (1 if entry["format"] == "video" else 0):
                    covers.append((entry["creative_id"], small))
            top += height + label + 30
        names.append(f"contact_sheet-{start // PER_SHEET + 1}.png")
        page.image.save(root / names[-1])
    if covers:
        columns, cell = 6, 380
        rows = math.ceil(len(covers) / columns)
        page = Page((columns * cell + 20, rows * (height + 70) + 20), "#ffffff")
        for number, (key, small) in enumerate(covers):
            row, column = divmod(number, columns)
            spot = (20 + column * cell, 20 + row * (height + 70))
            page.image.paste(small, (spot[0], spot[1] + 40))
            page.text(key, (spot[0], spot[1], cell - 20, 36), 26, "#141414", weight=600)
        page.image.save(root / "overview.png")
        names.insert(0, "overview.png")
    return names


def _report(entries: list[dict], seconds: float, language: str) -> dict:
    """What was made, what was refused, how long it took and what it cost."""
    good = [entry for entry in entries if entry["approved"]]
    return {
        "requested": len(entries),
        "passed_automatic_checks": len(good),
        "rejected": {e["creative_id"]: e["reasons"] for e in entries if not e["approved"]},
        "human_review_open": len(good),
        "by_format_and_platform": dict(
            sorted(Counter(f"{entry['format']}, {entry['platform']}" for entry in good).items())
        ),
        "by_persona": dict(sorted(Counter(entry["persona"] for entry in good).items())),
        "stories": len({entry["story"] for entry in good}),
        "reused": sum(entry["reused"] for entry in entries),
        "seconds": round(seconds, 1),
        "seconds_by_ad": {entry["creative_id"]: entry["seconds"] for entry in entries},
        "cost": {
            "paid_services_eur": 0,
            "language_model_calls": 0,
            "note": "Drawn on this computer. Electricity and working time are not measured.",
        },
        "measured": {entry["creative_id"]: entry["measured"] for entry in good},
        "not_checked_automatically": load_settings("gallery", language)["human_review"],
    }


def _write_index(
    root: Path,
    batch: str,
    campaign: str,
    entries: list[dict],
    report: dict,
    sheets: list[str],
    language: str,
) -> None:
    words = load_settings("gallery", language)
    data = {
        "batch": batch,
        "campaign": campaign,
        "note": words["note"],
        "human_review": words["human_review"],
        "creatives": entries,
    }
    for name, content in (("index", data), ("quality_report", report)):
        text = json.dumps(content, ensure_ascii=False, indent=2)
        (root / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    with (root / "index.csv").open("w", encoding="utf-8", newline="") as file:
        table = csv.DictWriter(file, CSV_FIELDS, extrasaction="ignore")
        table.writeheader()
        for entry in entries:
            texts = " | ".join(entry["texts_to_check"])
            table.writerow({**entry, "files": " ".join(entry["files"]), "texts_to_check": texts})
    seconds = str(report["seconds"])
    summary = words["passed"].format(
        passed=report["passed_automatic_checks"],
        requested=report["requested"],
        seconds=seconds.replace(".", ",") if language == "de" else seconds,
        reused=report["reused"],
    )
    shown = {"sheets": sheets, "words": words, "summary": summary, "language": language}
    page = render_to_string("creative/index.html", {**data, **shown})
    (root / "index.html").write_text(page, encoding="utf-8")
