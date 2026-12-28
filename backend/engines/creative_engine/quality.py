"""Look at finished pictures and files again. Nothing here trusts what the renderer reports."""

import math
from itertools import combinations
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageStat

from engines.creative_engine.draw import MIN_CONTRAST, Corners, Page, Text

SMALLEST_TEXT = 26  # Pixels on a 1080 wide picture, about what stays readable on a phone.


def _inside(point: tuple[float, float], area: Corners) -> bool:
    sides = [
        (x2 - x1) * (point[1] - y1) - (y2 - y1) * (point[0] - x1)
        for (x1, y1), (x2, y2) in zip(area, (*area[1:], area[0]), strict=True)
    ]
    return min(sides) >= 0 or max(sides) <= 0


def _hides(paper: Corners, text: Text) -> bool:
    """Whether a paper lies on any part of a text drawn before it."""
    x1, y1, x2, y2 = text.bounds
    a, b, c, d = text.corners or ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
    steps = [(n / 12, m / 8) for n in range(13) for m in range(9)]
    points = [
        tuple(
            (a[i] * (1 - s) + b[i] * s) * (1 - t) + (d[i] * (1 - s) + c[i] * s) * t for i in (0, 1)
        )
        for s, t in steps
    ]
    return any(_inside((x, y), paper) for x, y in points)


def check_page(page: Page, safe: tuple[float, float, float, float]) -> list[str]:
    """Text must fit, stay inside the free area, be readable and not overlap other text."""
    (width, height), (left, top, right, bottom) = page.size, safe
    slack = width * 0.006
    free = (
        width * left - slack,
        height * top - slack,
        width * (1 - right) + slack,
        height * (1 - bottom) + slack,
    )
    problems = [f"text is covered: {text}" for text in page.covered]
    for text in page.texts:
        x1, y1, x2, y2 = text.bounds
        area = (0, 0, width, height) if text.is_picture else free
        if not text.fits:
            problems.append(f"text does not fit: {text.text}")
        elif x1 < area[0] or y1 < area[1] or x2 > area[2] or y2 > area[3]:
            problems.append(f"text leaves the safe area: {text.text}")
        if text.contrast < MIN_CONTRAST:
            problems.append(f"too little contrast: {text.text}")
        if text.size < SMALLEST_TEXT * width / 1080:
            problems.append(f"text is too small: {text.text}")
    for one, other in combinations(page.texts, 2):
        a, b = one.bounds, other.bounds
        if other.paper:
            if _hides(other.paper, one):
                problems.append(f"text is covered: {one.text}")
        elif a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
            problems.append(f"texts overlap: {one.text} / {other.text}")
    return problems


def check_message(pages: list[Page], words: dict) -> list[str]:
    """The hook opens the ad, the call to action closes it, and the sender is named."""
    first, last = ({text.text for text in page.texts} for page in (pages[0], pages[-1]))
    every = {text.text for page in pages for text in page.texts}
    problems = []
    if " ".join(words["hook"].split()) not in first:
        problems.append("the hook is missing at the beginning")
    if " ".join(words["cta"].split()) not in last:
        problems.append("the call to action is missing at the end")
    if words["name"] not in every:
        problems.append("the sender is missing")
    if not any(words["persona"] in text for text in every):
        problems.append("the message for the persona is missing")
    return problems


def measure(pages: list[Page]) -> dict:
    """The weakest values of an ad, as evidence for the quality report."""
    texts = [(text, page.size[0]) for page in pages for text in page.texts]
    return {
        "pages_checked": len(pages),
        "texts_checked": len(texts),
        "smallest_text_at_1080": round(min(text.size * 1080 / wide for text, wide in texts)),
        "lowest_contrast": round(min(text.contrast for text, _ in texts), 1),
    }


def check_picture(path: Path, size: tuple[int, int]) -> list[str]:
    try:
        with Image.open(path) as picture:
            picture.load()
            kind, found = picture.format, picture.size
            varied = max(ImageStat.Stat(picture.convert("RGB")).stddev) > 5
    except (OSError, SyntaxError):
        return [f"{path.name} is not a readable picture"]
    problems = [] if varied else [f"{path.name} is empty"]
    if kind != "PNG" or found != size:
        problems.append(f"{path.name} is {kind} {found}, expected PNG {size}")
    return problems


def check_film(path: Path, size: tuple[int, int], seconds: float, rules: dict) -> list[str]:
    """Decode every frame: size, length, movement and a still end card."""
    samples = []
    try:
        frames = imageio_ffmpeg.read_frames(str(path), pix_fmt="rgb24")
        info = next(frames)
        for frame in frames:
            samples.append(frame[:: max(len(frame) // 4001, 1)])
    except (OSError, RuntimeError, StopIteration):
        return [f"{path.name} is not a playable video"]
    problems = []
    if tuple(info["source_size"]) != size or not math.isclose(
        info["fps"], rules["fps"], abs_tol=0.1
    ):
        problems.append(f"{path.name} has the wrong size or frame rate")
    if info["codec"] != "h264" or not info["pix_fmt"].startswith("yuv420p"):
        problems.append(f"{path.name} has a format that some players cannot show")
    if len(samples) != round(seconds * rules["fps"]):
        problems.append(f"{path.name} has {len(samples)} readable frames, expected {seconds} s")
        return problems
    if not rules["min_seconds"] <= seconds <= rules["max_seconds"]:
        problems.append(f"{path.name} has the wrong length")

    def change(one: bytes, other: bytes) -> float:
        return sum(abs(a - b) for a, b in zip(one, other, strict=True)) / len(one)

    still = round(rules["end_card_seconds"] * rules["fps"])
    moving = [change(a, b) for a, b in zip(samples, samples[1:-still], strict=False)]
    if sum(value > 0.5 for value in moving) < rules["fps"]:
        problems.append(f"{path.name} hardly moves")
    if max(change(samples[-still], frame) for frame in samples[-still:]) > 3:
        problems.append(f"{path.name} has no still end card")
    return problems


def check_index(root: Path, entries: list[dict]) -> list[str]:
    """Every listed file exists below the approved folder, and nothing else lies there."""
    approved = root / "approved"
    listed = [name for entry in entries if entry["approved"] for name in entry["files"]]
    problems = [f"the index names a missing file: {n}" for n in listed if not (root / n).is_file()]
    found = {path.relative_to(root).as_posix() for path in approved.rglob("*") if path.is_file()}
    problems += [f"a file is not in the index: {name}" for name in sorted(found - set(listed))]
    owners: dict[tuple, str] = {}
    for entry in entries:
        if entry["approved"]:
            same = tuple(entry["digests"].values())
            if owners.setdefault(same, entry["creative_id"]) != entry["creative_id"]:
                problems.append(f"{entry['creative_id']} looks exactly like {owners[same]}")
        if entry["format"] == "carousel" and entry["approved"]:
            wanted = [f"slide-{n}.png" for n in range(1, len(entry["files"]) + 1)]
            if [Path(name).name for name in entry["files"]] != wanted or len(wanted) < 3:
                problems.append(f"{entry['creative_id']}: the slides are not in order")
    return problems
