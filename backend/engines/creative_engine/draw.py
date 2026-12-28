"""Drawing tools: text that must fit its box, and original illustrations made of simple shapes."""

import math
import random
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).parents[2] / "creative" / "assets"
SHARP = 3  # Shapes are drawn larger and scaled down, because Pillow does not smooth edges.
MIN_CONTRAST = 4.5  # WCAG AA for normal text.
Corners = tuple[tuple[float, float], ...]
Box = tuple[float, float, float, float]  # x, y, width, height


class MissingAsset(Exception):
    """A font or image named in the settings does not exist."""


@dataclass
class Text:
    """What was really drawn, for the checks."""

    text: str
    size: int
    bounds: tuple[int, int, int, int]
    contrast: float
    fits: bool
    is_picture: bool = False  # Part of an illustration, such as a paper note.
    corners: Corners = ()  # The turned text of a note, relative to the picture until placed.
    paper: Corners = ()  # The note itself, which hides whatever was drawn before.

    def moved(self, center: tuple[float, float]) -> "Text":
        def move(points: Corners) -> Corners:
            return tuple((x + center[0], y + center[1]) for x, y in points)

        corners = move(self.corners)
        xs, ys = zip(*corners, strict=True)
        area = (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))
        return replace(self, bounds=area, corners=corners, paper=move(self.paper))


@lru_cache(maxsize=256)
def font(name: str, size: int, weight: int) -> ImageFont.FreeTypeFont:
    path = ASSETS / name
    if Path(name).name != name or not path.is_file():
        raise MissingAsset(f"missing asset {name}")
    found = ImageFont.truetype(str(path), size)
    found.set_variation_by_axes([weight])
    return found


def contrast(one: str, other: str) -> float:
    def light(color: str) -> float:
        parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    low, high = sorted((light(one), light(other)))
    return (high + 0.05) / (low + 0.05)


def _worst_contrast(ink: str, behind: Image.Image) -> float:
    """Contrast with every colour that really covers a notable part of the background."""
    small = behind.convert("RGB").resize((40, 12), Image.Resampling.NEAREST)
    data = small.tobytes()
    counts = Counter(data[start : start + 3].hex() for start in range(0, len(data), 3))
    common = [f"#{color}" for color, count in counts.items() if count >= 0.12 * 480]
    return min((contrast(ink, color) for color in common), default=21)


def _balanced(text: str, face: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """The same number of lines, but no single short word at the end."""
    result = []
    for part in text.split("\n"):
        lines, narrow = _wrap(part, face, width), width
        while narrow > width * 0.5:
            narrow -= width * 0.02
            closer = _wrap(part, face, narrow)
            if len(closer) > len(lines) or max(map(face.getlength, closer)) > narrow:
                break
            lines = closer
        result += lines
    return result


def _wrap(text: str, face: ImageFont.FreeTypeFont, width: float) -> list[str]:
    lines = []
    for part in text.split("\n"):
        line = ""
        for word in part.split():
            longer = f"{line} {word}".strip()
            if line and face.getlength(longer) > width:
                lines.append(line)
                line = word
            else:
                line = longer
        lines.append(line)
    return lines


@dataclass
class Page:
    """One picture and a record of the text on it."""

    size: tuple[int, int]
    ground: str
    image: Image.Image = field(init=False)
    texts: list[Text] = field(default_factory=list)
    covered: list[str] = field(default_factory=list)  # Texts that something was painted over.

    def __post_init__(self):
        self.image = Image.new("RGB", self.size, self.ground)

    def text(
        self,
        text: str,
        box: Box,
        size: int,
        color: str,
        *,
        on: str | None = None,
        face: str = "Figtree.ttf",
        weight: int = 800,
        smallest: float = 0.6,
        leading: float = 1.04,
        align: str = "left",
        valign: str = "top",
        most_lines: int = 20,
        in_picture: bool = False,
        balance: bool = False,
    ) -> int:
        """Draw the text as large as the box allows and return where it ends.

        Below the smallest share of the wished size it counts as overflowing.
        """
        x, y, width, height = box
        least, actual = max(int(size * smallest), 8), size
        while True:
            used = font(face, actual, weight)
            lines = (_balanced if balance else _wrap)(text, used, width)
            step = actual * leading
            tall = step * (len(lines) - 1) + actual
            wide = max(map(used.getlength, lines))
            fits = wide <= width and tall <= height and len(lines) <= most_lines
            if fits or actual - 2 < least:
                break
            actual -= 2
        top = y + {"top": 0, "middle": (height - tall) / 2, "bottom": height - tall}[valign]
        draw = ImageDraw.Draw(self.image)
        behind = self.image.copy()
        bounds = []
        for number, line in enumerate(lines):
            shift = {"left": 0, "center": 0.5}[align] * (width - used.getlength(line))
            # Placed by the baseline, so lines with and without umlauts keep the same distance.
            place = (x + shift, top + number * step + actual * 0.8)
            draw.text(place, line, font=used, fill=color, anchor="ls")
            bounds.append(draw.textbbox(place, line, font=used, anchor="ls"))
        lefts, tops, rights, bottoms = zip(*bounds, strict=True)
        area = (int(min(lefts)), int(min(tops)), int(max(rights)), int(max(bottoms)))
        seen = _worst_contrast(color, behind.crop(area))
        clear = min(contrast(color, on or self.ground), seen)
        whole = " ".join(text.split())
        self.texts.append(Text(whole, actual, area, clear, fits, in_picture))
        return round(top + tall)

    def shape(self, kind: str, box: Box, color: str, radius: float = 0) -> None:
        x, y, w, h = box
        paint = Image.new("L", (round(w) * SHARP, round(h) * SHARP), 0)
        draw = ImageDraw.Draw(paint)
        area = (0, 0, paint.width - 1, paint.height - 1)
        if kind == "ellipse":
            draw.ellipse(area, fill=255)
        else:
            draw.rounded_rectangle(area, radius * SHARP, fill=255)
        self._paint(paint.resize((round(w), round(h)), Image.Resampling.LANCZOS), (x, y), color)

    def polygon(self, points: list[tuple[float, float]], color: str) -> None:
        self._trace(points, color, 0)

    def lines(self, points: list[tuple[float, float]], color: str, width: float) -> None:
        """One connected line with round corners and ends."""
        self._trace(points, color, width)

    def _trace(self, points: list[tuple[float, float]], color: str, width: float) -> None:
        xs, ys = zip(*points, strict=True)
        left, top = math.floor(min(xs) - width), math.floor(min(ys) - width)
        size = (math.ceil(max(xs) + width) - left + 1, math.ceil(max(ys) + width) - top + 1)
        paint = Image.new("L", (size[0] * SHARP, size[1] * SHARP), 0)
        draw = ImageDraw.Draw(paint)
        moved = [((x - left) * SHARP, (y - top) * SHARP) for x, y in points]
        if width:
            draw.line(moved, fill=255, width=round(width * SHARP), joint="curve")
            r = width * SHARP / 2
            for x, y in (moved[0], moved[-1]):
                draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
        else:
            draw.polygon(moved, fill=255)
        self._paint(paint.resize(size, Image.Resampling.LANCZOS), (left, top), color)

    def _paint(self, mask: Image.Image, spot: tuple[float, float], color: str) -> None:
        place = (round(spot[0]), round(spot[1]))
        self.image.paste(Image.new("RGB", mask.size, color), place, mask)
        self._cover(mask, place)

    def _cover(self, mask: Image.Image, spot: tuple[int, int]) -> None:
        """Remember earlier texts that this mask hides. Turned notes have their own check."""
        for text in self.texts:
            x1, y1, x2, y2 = text.bounds
            part = mask.crop((x1 - spot[0], y1 - spot[1], x2 - spot[0], y2 - spot[1]))
            if not text.corners and any(part.histogram()[129:]):
                self.covered.append(text.text)

    def button(self, text: str, box: Box, color: str, ink: str) -> None:
        x, y, w, h = box
        self.shape("rounded", box, color, h / 2)
        inner = (x + h * 0.4, y, w - h * 0.8, h)
        self.text(
            text,
            inner,
            round(h * 0.42),
            ink,
            on=color,
            weight=700,
            align="center",
            valign="middle",
            most_lines=1,
        )

    def stick(self, picture: Image.Image, center: tuple[float, float], text: Text) -> None:
        """Place a note and remember where its text and its paper are."""
        self.place(picture, center)
        self.texts.append(text.moved(center))

    def place(self, picture: Image.Image, center: tuple[float, float]) -> None:
        spot = (round(center[0] - picture.width / 2), round(center[1] - picture.height / 2))
        self.image.paste(picture, spot, picture)
        self._cover(picture.getchannel("A"), spot)

    def stamp(self, part: "Page", spot: tuple[float, float], mask: Image.Image | None = None):
        """Put a smaller page with its text on this one."""
        place = (round(spot[0]), round(spot[1]))
        mask = mask or Image.new("L", part.size, 255)
        self.image.paste(part.image, place, mask)
        self._cover(mask, place)
        for text in part.texts:
            x1, y1, x2, y2 = text.bounds
            area = (x1 + place[0], y1 + place[1], x2 + place[0], y2 + place[1])
            self.texts.append(replace(text, bounds=area, is_picture=True))


# One bowl holds four of these. Colours are those of the food, not of the brand.
def _leaves(draw, spot, unit, dice):
    for _ in range(26):
        x, y = spot(dice)
        w, h = unit * dice.uniform(0.09, 0.15), unit * dice.uniform(0.05, 0.08)
        draw.ellipse(
            (x - w, y - h, x + w, y + h), fill=dice.choice(["#3f8f3f", "#6dbb4a", "#2f7434"])
        )


def _tomatoes(draw, spot, unit, dice):
    for _ in range(9):
        x, y = spot(dice)
        r = unit * dice.uniform(0.07, 0.095)
        draw.ellipse((x - r, y - r, x + r, y + r), fill="#d93a2b")
        draw.ellipse((x - r * 0.72, y - r * 0.72, x + r * 0.72, y + r * 0.72), fill="#f0644c")
        for turn in range(3):
            dx, dy = math.cos(turn * 2.1) * r * 0.36, math.sin(turn * 2.1) * r * 0.36
            draw.ellipse(
                (x + dx - r * 0.16, y + dy - r * 0.16, x + dx + r * 0.16, y + dy + r * 0.16),
                fill="#f7c65b",
            )


def _grains(draw, spot, unit, dice):
    for _ in range(230):
        x, y = spot(dice)
        w, h = (0.028, 0.012) if dice.random() < 0.5 else (0.013, 0.026)
        draw.ellipse(
            (x - unit * w, y - unit * h, x + unit * w, y + unit * h),
            fill=dice.choice(["#fff6dc", "#f3e3b8", "#fffdf4"]),
        )


def _cucumber(draw, spot, unit, dice):
    for _ in range(9):
        x, y = spot(dice)
        r = unit * 0.1
        draw.ellipse((x - r, y - r, x + r, y + r), fill="#2f7434")
        draw.ellipse((x - r * 0.84, y - r * 0.84, x + r * 0.84, y + r * 0.84), fill="#d5efac")
        draw.ellipse((x - r * 0.4, y - r * 0.4, x + r * 0.4, y + r * 0.4), fill="#b7dd84")


def _carrots(draw, spot, unit, dice):
    for _ in range(42):
        x, y = spot(dice)
        turn, length = dice.uniform(0, 3.1), unit * 0.13
        dx, dy = math.cos(turn) * length, math.sin(turn) * length
        draw.line(
            (x - dx, y - dy, x + dx, y + dy),
            fill=dice.choice(["#f08a24", "#ffa53d"]),
            width=max(1, round(unit * 0.032)),
        )


def _chickpeas(draw, spot, unit, dice):
    for _ in range(32):
        x, y = spot(dice)
        r = unit * 0.045
        draw.ellipse((x - r, y - r, x + r, y + r), fill="#c98f3c")
        draw.ellipse((x - r * 0.8, y - r * 0.9, x + r * 0.7, y + r * 0.6), fill="#ecc06c")


FOOD = {
    "leaves": (_leaves, "#2f7434"),
    "tomatoes": (_tomatoes, "#c9402f"),
    "grains": (_grains, "#eedba8"),
    "cucumber": (_cucumber, "#9fcf72"),
    "carrots": (_carrots, "#e07a1c"),
    "chickpeas": (_chickpeas, "#b67f33"),
}
BOWLS = [
    ("grains", "leaves", "tomatoes", "chickpeas"),
    ("leaves", "carrots", "cucumber", "grains"),
    ("tomatoes", "grains", "carrots", "leaves"),
    ("chickpeas", "cucumber", "leaves", "tomatoes"),
]


@lru_cache(maxsize=32)
def bowl(size: int, recipe: int, rim: str = "#f9ffe9") -> Image.Image:
    """A lunch bowl from above. The same recipe always looks the same."""
    big = size * 2
    dice = random.Random(recipe)  # noqa: S311 - only for the picture
    center, inner = big / 2, big * 0.39
    picture = Image.new("RGBA", (big, big))
    draw = ImageDraw.Draw(picture)
    draw.ellipse((big * 0.03, big * 0.05, big * 0.99, big * 0.99), fill=(0, 0, 0, 46))
    draw.ellipse((big * 0.02, big * 0.02, big * 0.96, big * 0.96), fill=rim)
    draw.ellipse((big * 0.075, big * 0.075, big * 0.905, big * 0.905), fill="#d9ddcf")
    center = big * 0.49
    turned = dice.uniform(0, 90)
    for part, food in enumerate(BOWLS[recipe % len(BOWLS)]):
        fill, base = FOOD[food]
        start = turned + part * 90
        layer = Image.new("RGB", (big, big), base)

        def spot(dice, start=start):
            angle, far = (
                math.radians(start + dice.uniform(-4, 94)),
                inner * math.sqrt(dice.random()),
            )
            return center + math.cos(angle) * far, center + math.sin(angle) * far

        fill(ImageDraw.Draw(layer), spot, inner, dice)
        mask = Image.new("L", (big, big), 0)
        area = (center - inner, center - inner, center + inner, center + inner)
        ImageDraw.Draw(mask).pieslice(area, start, start + 91, fill=255)
        picture.paste(layer, (0, 0), mask)
    return picture.resize((size, size), Image.Resampling.LANCZOS)


def note(text: str, size: int, paper: str, ink: str, angle: float) -> tuple[Image.Image, Text]:
    """A paper note with handwriting, already turned."""
    page = Page((size, round(size * 0.86)), paper)
    w, h = page.size
    page.text(
        text,
        (w * 0.1, h * 0.13, w * 0.8, h * 0.72),
        round(size * 0.26),
        ink,
        face="Caveat.ttf",
        weight=700,
        leading=0.84,
        valign="middle",
        smallest=0.5,
    )
    # A folded corner and a soft shadow make it paper.
    fold = round(size * 0.13)
    shade = ImageDraw.Draw(page.image)
    shade.polygon([(w - fold, h), (w, h - fold), (w, h)], fill="#ff00ff")
    paper_mask = Image.new("L", page.size, 255)
    ImageDraw.Draw(paper_mask).polygon([(w - fold, h), (w, h - fold), (w, h)], fill=0)
    shade.polygon([(w - fold, h), (w, h - fold), (w - fold, h - fold)], fill="#d8d8bd")
    edge = round(size * 0.05)
    whole = Image.new("RGBA", (w + 2 * edge, h + 2 * edge))
    ImageDraw.Draw(whole).rectangle(
        (edge * 1.3, edge * 1.6, edge + w - fold * 0.6, edge * 1.5 + h), fill=(0, 0, 0, 48)
    )
    whole.paste(page.image, (edge, edge), paper_mask)
    turn = math.radians(angle)

    def turned(x1: float, y1: float, x2: float, y2: float) -> Corners:
        points = [(x - w / 2, y - h / 2) for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))]
        return tuple(
            (x * math.cos(turn) + y * math.sin(turn), y * math.cos(turn) - x * math.sin(turn))
            for x, y in points
        )

    drawn = replace(
        page.texts[0],
        is_picture=True,
        corners=turned(*page.texts[0].bounds),
        paper=turned(0, 0, w, h),
    )
    return whole.rotate(angle, Image.Resampling.BICUBIC, expand=True), drawn
