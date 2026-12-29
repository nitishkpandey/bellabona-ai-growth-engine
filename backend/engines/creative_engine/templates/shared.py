"""Shared parts of all layouts, and the first two: lunch notes and the canteen floor plan.

Each layout composes a static ad, carousel slides and a film differently.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from PIL import Image, ImageDraw

from engines.creative_engine.draw import Page, bowl, note

ANGLES = [-7, 5, -3, 8, 4, -6, 6, -4]


@dataclass(frozen=True)
class Sheet:
    """Size, margins and colours for one format."""

    size: tuple[int, int]
    safe: tuple[float, float, float, float]  # Free share on the left, top, right and bottom.
    theme: dict

    @property
    def unit(self) -> float:
        return self.size[0] / 1080

    @property
    def area(self) -> tuple[float, float, float, float]:
        (w, h), (left, top, right, bottom) = self.size, self.safe
        return w * left, h * top, w * (1 - left - right), h * (1 - top - bottom)

    def page(self, panel: bool = False) -> Page:
        return Page(self.size, self.theme["panel" if panel else "ground"])


@dataclass(frozen=True)
class Film:
    seconds: float
    frame: Callable[[float], Image.Image]
    stills: list[Page]  # The finished pictures between the movements, for the text checks.


def ease(value: float) -> float:
    """From 0 to 1 with a soft end."""
    return 1 - (1 - min(max(value, 0), 1)) ** 3


def brand_name(page: Page, sheet: Sheet, words: dict, color: str, on: str) -> None:
    x, y, w, _ = sheet.area
    page.text(words["name"], (x, y, w, 60 * sheet.unit), round(46 * sheet.unit), color, on=on)


def end_card(sheet: Sheet, words: dict, recipe: int | None) -> Page:
    """Price and next step on the panel, with one large bowl cut off by the edge if wanted."""
    page, theme = sheet.page(panel=True), sheet.theme
    ink, on, u = theme["panel_ink"], theme["panel"], sheet.unit
    x, y, w, h = sheet.area
    brand_name(page, sheet, words, ink, on)
    price, _, unit = words["price_line"].partition(" € ")
    price = f"{price} €"
    if not unit:  # In English the sign comes first.
        price, _, unit = words["price_line"].partition(" per ")
        unit = f"per {unit}"
    tall = sheet.size[1] / sheet.size[0] > 1.1
    end = page.text(
        price,
        (x, y + h * 0.13, w, h * 0.4),
        round((190 if tall else 150) * u),
        ink,
        on=on,
        weight=900,
        leading=0.92,
    )
    end = page.text(unit, (x, end + 10 * u, w, 60 * u), round(52 * u), ink, on=on, weight=700)
    end = page.text(
        words["persona"],
        (x, end + 26 * u, w * 0.86, 130 * u),
        round(42 * u),
        ink,
        on=on,
        weight=500,
        leading=1.16,
    )
    page.button(
        words["cta"],
        (x, end + 44 * u, w * 0.78, 104 * u),
        theme["panel_button"],
        theme["panel_button_ink"],
    )
    if recipe is not None:
        top, room = free_room(page, sheet)
        size = round(sheet.size[0] * (0.8 if room < 0.4 * sheet.size[0] else 1.05))
        spot = (sheet.size[0] * 0.8, top + room * 0.3 + size / 2)
        page.place(bowl(size, recipe, theme["rim"]), spot)
    return page


def free_room(page: Page, sheet: Sheet) -> tuple[float, float]:
    """Where the space below the button of an end card begins, and how high it is."""
    top = page.texts[-1].bounds[3] + 46 * sheet.unit
    return top, sheet.size[1] - top


def headline(page: Page, sheet: Sheet, text: str, box: tuple, size: float, **more) -> int:
    """Large text. Every sentence starts on a new line, and dots on capitals get more room."""
    leading = 1.04 if set(text) & set("ÄÖÜ") else 0.96
    style = {
        "color": sheet.theme["ink"],
        "weight": 900,
        "leading": leading,
        "balance": True,
        **more,
    }
    return page.text(re.sub(r"(?<=[.?!]) ", "\n", text), box, round(size * sheet.unit), **style)


def small(page: Page, sheet: Sheet, text: str, box: tuple, size: float = 42, **more) -> int:
    style = {"color": sheet.theme["quiet"], "weight": 600, "leading": 1.14, **more}
    return page.text(text, box, round(size * sheet.unit), **style)


def footer(page: Page, sheet: Sheet, words: dict) -> float:
    """Name and button at the lower edge of a static ad. Returns where they begin."""
    x, y, w, h = sheet.area
    theme, u = sheet.theme, sheet.unit
    top = y + h - 100 * u
    brand_name(page, replace_top(sheet, top + 24 * u), words, theme["ink"], theme["ground"])
    box = (x + w * 0.38, top, w * 0.62, 100 * u)
    page.button(words["cta"], box, theme["button"], theme["button_ink"])
    return top


def bubble(page: Page, sheet: Sheet, text: str, box: tuple, color: str, ink: str, tail: float):
    """A speech bubble. The tail is a share of the width, counted from the left."""
    x, y, w, h = box
    u, foot = sheet.unit, x + w * tail
    page.shape("rounded", box, color, 44 * u)
    points = [
        (foot - 34 * u, y + h - 4),
        (foot + 34 * u, y + h - 4),
        (foot - 30 * u, y + h + 54 * u),
    ]
    page.polygon(points, color)
    inner = (x + 40 * u, y + 24 * u, w - 80 * u, h - 48 * u)
    page.text(text, inner, round(h * 0.4), ink, on=color, weight=700, valign="middle", smallest=0.4)


def slide_left(below: Image.Image, above: Image.Image, share: float) -> Image.Image:
    edge = round(below.width * (1 - share))
    result = Image.new("RGB", below.size)
    result.paste(below, (edge - below.width, 0))
    result.paste(above, (edge, 0))
    return result


def open_circle(below: Image.Image, above: Image.Image, share: float) -> Image.Image:
    """The next picture grows out of the middle."""
    (w, h), mask = below.size, Image.new("L", below.size, 0)
    r = math.hypot(w, h) / 2 * share
    ImageDraw.Draw(mask).ellipse((w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r), fill=255)
    return Image.composite(above, below, mask)


def play(parts: list[tuple[float, Callable]], stills: list[Page], change: Callable) -> Film:
    """Show the parts one after the other, then the last still as the end card."""
    scenes = [*parts, (3.6, lambda now: stills[-1].image)]

    def frame(now: float) -> Image.Image:
        number = 0
        while number < len(scenes) - 1 and now >= scenes[number][0]:
            now -= scenes[number][0]
            number += 1
        image = scenes[number][1](now)
        if number and now < 0.45:
            seconds, before = scenes[number - 1]
            return change(before(seconds), image, ease(now / 0.45))
        return image

    return Film(sum(seconds for seconds, _ in scenes), frame, stills)


# Story 1: contradicting lunch notes


def _notes(sheet: Sheet, words: dict, box: tuple, columns: int, size: float, count: int):
    """Notes on a loose grid inside the box: picture, centre and text record."""
    x, y, w, h = box
    texts = words["notes"][:count]
    rows = math.ceil(len(texts) / columns)
    papers, found = sheet.theme["papers"], []
    for number, text in enumerate(texts):
        row, column = divmod(number, columns)
        picture, drawn = note(
            text, round(size), papers[number % len(papers)], "#1b2f6b", ANGLES[number % len(ANGLES)]
        )
        shift = (0.06 if row % 2 else -0.06) * w / columns
        center = (
            x + w * (column + 0.5) / columns + shift,
            y + h * (row + 0.5) / rows + (0.05 if column % 2 else -0.05) * h / rows,
        )
        found.append((picture, center, drawn))
    return found


def _stick(page: Page, notes: list) -> None:
    for picture, center, drawn in notes:
        page.stick(picture, center, drawn)


def _served(page: Page, sheet: Sheet, words: dict, box: tuple, size: float) -> None:
    """Four different bowls, each with the note that ordered it."""
    x, y, w, h = box
    centers = [(x + w * (0.25 + 0.5 * (n % 2)), y + h * (0.25 + 0.5 * (n // 2))) for n in range(4)]
    for number, center in enumerate(centers):
        page.place(bowl(round(size), number), center)
    papers = [paper for paper in sheet.theme["papers"] if paper != page.ground]
    for number, center in enumerate(centers):
        picture, drawn = note(
            words["notes"][number],
            round(size * 0.56),
            papers[number % len(papers)],
            "#1b2f6b",
            ANGLES[number],
        )
        page.stick(picture, (center[0] + size * 0.33, center[1] + size * 0.33), drawn)


def notes_static(sheet: Sheet, words: dict) -> Page:
    page, theme, u = sheet.page(), sheet.theme, sheet.unit
    x, y, w, h = sheet.area
    _stick(
        page, _notes(sheet, words, (x - 20 * u, y - 10 * u, w + 40 * u, h * 0.52), 3, 304 * u, 6)
    )
    end = page.text(
        words["hook"],
        (x, y + h * 0.55, w, min(h * 0.25, h * 0.45 - 240 * u)),
        round(104 * u),
        theme["ink"],
        weight=900,
        leading=0.98,
    )
    page.text(
        f"{words['facts'][0]} {words['persona']}",
        (x, end + 20 * u, w, 100 * u),
        round(40 * u),
        theme["quiet"],
        weight=600,
        leading=1.14,
    )
    brand_name(page, replace_top(sheet, y + h - 78 * u), words, theme["ink"], theme["ground"])
    page.button(
        words["cta"],
        (x + w * 0.39, y + h - 104 * u, w * 0.61, 104 * u),
        theme["button"],
        theme["button_ink"],
    )
    return page


def replace_top(sheet: Sheet, top: float) -> Sheet:
    left, _, right, bottom = sheet.safe
    return replace(sheet, safe=(left, top / sheet.size[1], right, bottom))


def notes_carousel(sheet: Sheet, words: dict) -> list[Page]:
    theme, u = sheet.theme, sheet.unit
    x, y, w, h = sheet.area
    first = sheet.page()
    first.text(
        words["hook"], (x, y, w, h * 0.7), round(158 * u), theme["ink"], weight=900, leading=0.94
    )
    _stick(
        first, _notes(sheet, words, (x + w * 0.5, y + h * 0.66, w * 0.5, h * 0.36), 1, 370 * u, 1)
    )
    brand_name(first, replace_top(sheet, y + h - 62 * u), words, theme["ink"], theme["ground"])

    second = sheet.page()
    box = (x * 0.7, y * 0.4, sheet.size[0] - x * 1.4, sheet.size[1] - y * 0.8)
    _stick(second, _notes(sheet, words, box, 3, 322 * u, 8))

    third = Page(sheet.size, theme["button"])
    third.text(
        words["question"],
        (x, y, w, h),
        round(168 * u),
        theme["button_ink"],
        weight=900,
        leading=0.96,
        valign="middle",
    )

    fourth = sheet.page(panel=True)
    end = fourth.text(
        words["facts"][0],
        (x, y, w, h * 0.2),
        round(84 * u),
        theme["panel_ink"],
        weight=900,
        leading=0.98,
    )
    end = fourth.text(
        words["facts"][1],
        (x, end + 14 * u, w, 56 * u),
        round(42 * u),
        theme["panel_ink"],
        weight=500,
    )
    _served(fourth, sheet, words, (x, end + 24 * u, w, y + h - end - 10 * u), 338 * u)
    return [first, second, third, fourth, end_card(sheet, words, 2)]


def notes_film(sheet: Sheet, words: dict) -> Film:
    """Notes slap onto the wall one by one, get swept away, and the bowls are what remains."""
    theme, u, (width, height) = sheet.theme, sheet.unit, sheet.size
    x, y, w, h = sheet.area
    wall = sheet.page()
    end = wall.text(
        words["hook"], (x, y, w, h * 0.44), round(120 * u), theme["ink"], weight=900, leading=0.96
    )
    empty = wall.image.copy()
    top, bottom = end + 50 * u, min(height * 0.985, end + 1190 * u)
    notes = _notes(
        sheet,
        words,
        (x * 0.6, top, width - x * 1.2, bottom - top),
        2 if height > width * 1.5 else 3,
        306 * u,
        8,
    )
    _stick(wall, notes)
    table = sheet.page()
    end = table.text(
        words["facts"][0],
        (x, y, w, h * 0.3),
        round(112 * u),
        theme["ink"],
        weight=900,
        leading=0.96,
    )
    end = table.text(
        words["facts"][1],
        (x, end + 18 * u, w, 120 * u),
        round(48 * u),
        theme["quiet"],
        weight=600,
        leading=1.12,
    )
    plain = table.image.copy()
    size = min(500 * u, (height - end) * 0.46)
    spots = [
        (width * (0.27 + 0.46 * (n % 2)), end + 30 * u + size * (0.5 + 1.02 * (n // 2)))
        for n in range(4)
    ]
    for number, spot in enumerate(spots):
        table.place(bowl(round(size), number), spot)
    card = end_card(sheet, words, 2)
    first, gap, sweep, serve, close = 0.7, 0.28, 3.6, 4.1, 6.4

    def frame(now: float) -> Image.Image:
        if now < serve:
            page = Page(sheet.size, theme["ground"])
            page.image = empty.copy()
            for number, (picture, center, _) in enumerate(notes):
                age = (now - first - number * gap) / 0.16
                if age < 0:
                    continue
                gone = max(now - sweep - 0.03 * number, 0) / 0.32
                scale = 1.5 - 0.5 * ease(age)
                shown = picture
                if scale > 1.01:
                    shown = picture.resize(
                        (round(picture.width * scale), round(picture.height * scale))
                    )
                page.place(shown, (center[0] - gone**2 * width * 1.3, center[1]))
            return page.image
        if now < close:
            page = Page(sheet.size, theme["ground"])
            page.image = plain.copy()
            for number, spot in enumerate(spots):
                grown = ease((now - serve - 0.14 * number) / 0.35)
                if grown > 0.05:
                    page.place(bowl(round(size), number).resize((round(size * grown),) * 2), spot)
            return page.image
        return slide_up(table.image, card.image, ease((now - close) / 0.45))

    return Film(close + 3.6, frame, [wall, table, card])


def slide_up(below: Image.Image, above: Image.Image, share: float) -> Image.Image:
    if share >= 1:
        return above
    result = below.copy()
    result.paste(above, (0, round(below.height * (1 - share))))
    return result


# Story 2: the floor plan of a canteen that disappears


@dataclass(frozen=True)
class Plan:
    """Rooms of a canteen inside a box. The dining room takes the lower part."""

    box: tuple[float, float, float, float]
    rooms: int

    @property
    def cells(self) -> list[tuple[float, float, float, float]]:
        x, y, w, h = self.box
        columns = math.ceil(self.rooms / 2)
        top = h * 0.58
        sizes = [columns, self.rooms - columns]
        return [
            (x + w * n / count, y + top * row / 2, w / count, top / 2)
            for row, count in enumerate(sizes)
            for n in range(count)
        ]

    @property
    def dining(self) -> tuple[float, float, float, float]:
        x, y, w, h = self.box
        return x, y + h * 0.58, w, h * 0.42

    def walls(self) -> list[tuple[float, float, float, float]]:
        x, y, w, h = self.box
        lines = [
            (x, y, x + w, y),
            (x + w, y, x + w, y + h),
            (x + w, y + h, x, y + h),
            (x, y + h, x, y),
        ]
        top = h * 0.58
        # Doors are gaps in the inner walls.
        for level in (y + top / 2, y + top):
            lines += [(x, level, x + w * 0.4, level), (x + w * 0.5, level, x + w, level)]
        for cx, cy, _, ch in self.cells:
            if cx > x:
                lines.append((cx, cy, cx, cy + ch * 0.62))
        return lines


def _lines(image: Image.Image, lines: list, color: str, width: float) -> None:
    """Smooth straight lines."""
    paint = Image.new("L", (image.width * 2, image.height * 2), 0)
    draw = ImageDraw.Draw(paint)
    for x1, y1, x2, y2 in lines:
        draw.line((x1 * 2, y1 * 2, x2 * 2, y2 * 2), fill=255, width=round(width * 2))
        for px, py in ((x1, y1), (x2, y2)):
            draw.ellipse((px * 2 - width, py * 2 - width, px * 2 + width, py * 2 + width), fill=255)
    mask = paint.resize(image.size, Image.Resampling.LANCZOS)
    image.paste(Image.new("RGB", image.size, color), (0, 0), mask)


def _dashes(line: tuple, length: float) -> list[tuple]:
    x1, y1, x2, y2 = line
    count = max(round(math.hypot(x2 - x1, y2 - y1) / length), 1)
    dx, dy = (x2 - x1) / count, (y2 - y1) / count
    return [
        (x1 + dx * n, y1 + dy * n, x1 + dx * (n + 0.45), y1 + dy * (n + 0.45)) for n in range(count)
    ]


def _fixtures(cell: tuple, kind: int) -> list[tuple]:
    """Simple plan symbols: stove, shelves, basins, racks, fan, lockers."""
    x, y, w, h = cell
    a, b, c, d = x + w * 0.14, y + h * 0.5, x + w * 0.86, y + h * 0.84
    frame = [(a, b, c, b), (c, b, c, d), (c, d, a, d), (a, d, a, b)]
    middle = (b + d) / 2
    if kind % 6 == 0:
        rings = []
        for n in range(4):
            cx, r = a + (c - a) * (n + 0.5) / 4, (d - b) * 0.26
            points = [
                (cx + math.cos(t * math.pi / 8) * r, middle + math.sin(t * math.pi / 8) * r)
                for t in range(17)
            ]
            rings += [(*p, *q) for p, q in zip(points, points[1:], strict=False)]
        return frame + rings
    if kind % 6 == 1:
        return frame + [(a, b + (d - b) * n / 3, c, b + (d - b) * n / 3) for n in (1, 2)]
    if kind % 6 == 2:
        return frame + [((a + c) / 2, b, (a + c) / 2, d), (a, middle, c, middle)]
    if kind % 6 == 3:
        return [(a + (c - a) * n / 5, b, a + (c - a) * n / 5, d) for n in range(6)]
    if kind % 6 == 4:
        return frame + [(a, b, c, d), (a, d, c, b)]
    return frame + [(a + (c - a) * n / 4, b, a + (c - a) * n / 4, d) for n in (1, 2, 3)]


def _dining(page: Page, sheet: Sheet, plan: Plan, words: dict) -> None:
    """The only room that stays: a long table with four bowls."""
    theme, u = sheet.theme, sheet.unit
    x, y, w, h = plan.dining
    page.shape("rounded", (x, y, w, h), theme["panel"], 0)
    table = (x + w * 0.06, y + h * 0.3, w * 0.88, h * 0.56)
    page.shape("rounded", table, "#feaccf", 26 * u)
    size = min(table[3] * 0.86, table[2] / 4.4)
    for number in range(4):
        spot = (table[0] + table[2] * (number + 0.5) / 4, table[1] + table[3] / 2)
        page.place(bowl(round(size), number), spot)
    page.text(
        words["table"],
        (x + w * 0.06, y + h * 0.06, w * 0.88, h * 0.2),
        round(38 * u),
        theme["panel_ink"],
        on=theme["panel"],
        weight=700,
        valign="middle",
    )


def _draw_plan(
    page: Page, sheet: Sheet, plan: Plan, words: dict, built: bool, crossed: bool = False
) -> None:
    """built shows the whole canteen, otherwise the side rooms are only dashed traces."""
    theme, u = sheet.theme, sheet.unit
    if built:
        fixtures = [line for n, cell in enumerate(plan.cells) for line in _fixtures(cell, n)]
        _lines(page.image, fixtures, theme["quiet"], 3 * u)
        _lines(page.image, plan.walls(), theme["ink"], 8 * u)
        if crossed:  # Drawn below the room names, so they stay readable.
            left, top, wide, tall = plan.box
            stroke = (
                left + wide * 0.015,
                top + tall * 0.555,
                left + wide * 0.985,
                top + tall * 0.025,
            )
            _lines(page.image, [stroke], "#feaccf", 13 * u)
        for (x, y, w, h), name in zip(plan.cells, words["rooms"], strict=True):
            page.text(
                name,
                (x + w * 0.1, y + h * 0.14, w * 0.82, h * 0.26),
                round(34 * u),
                theme["ink"],
                weight=600,
                valign="middle",
            )
    else:
        traces = [dash for line in plan.walls() for dash in _dashes(line, 26 * u)]
        _lines(page.image, traces, "#2f5b48", 4 * u)
    _dining(page, sheet, plan, words)


def plan_static(sheet: Sheet, words: dict) -> Page:
    """Square: the claim above, the plan bleeding over the full width below."""
    page, theme, u = sheet.page(), sheet.theme, sheet.unit
    x, y, w, h = sheet.area
    end = page.text(
        words["hook"], (x, y, w, h * 0.27), round(112 * u), theme["ink"], weight=900, leading=0.96
    )
    end = page.text(
        f"{words['facts'][0]} {words['persona']}",
        (x, end + 16 * u, w, 92 * u),
        round(35 * u),
        theme["quiet"],
        weight=600,
        leading=1.16,
    )
    foot = y + h - 92 * u
    plan = Plan((x, end + 28 * u, w, foot - end - 56 * u), len(words["rooms"]))
    _draw_plan(page, sheet, plan, words, built=True, crossed=True)
    brand_name(page, replace_top(sheet, foot + 22 * u), words, theme["ink"], theme["ground"])
    page.button(
        words["cta"], (x + w * 0.42, foot, w * 0.58, 92 * u), theme["button"], theme["button_ink"]
    )
    return page


def plan_carousel(sheet: Sheet, words: dict) -> list[Page]:
    theme, u = sheet.theme, sheet.unit
    x, y, w, h = sheet.area
    first = sheet.page()
    first.text(
        words["hook"], (x, y, w, h * 0.8), round(172 * u), theme["ink"], weight=900, leading=0.94
    )
    brand_name(first, replace_top(sheet, y + h - 62 * u), words, theme["ink"], theme["ground"])
    pages = [first]
    for text, built in ((words["need"], True), (words["contrast"], False)):
        page = sheet.page()
        end = page.text(text, (x, y, w, h * 0.2), round(74 * u), theme["ink"], weight=800)
        _draw_plan(
            page,
            sheet,
            Plan((x, end + 36 * u, w, y + h - end - 36 * u), len(words["rooms"])),
            words,
            built,
        )
        pages.append(page)
    fourth = Page(sheet.size, "#feaccf")
    end = fourth.text(
        words["facts"][0], (x, y, w, h * 0.45), round(112 * u), "#043020", weight=900, leading=0.96
    )
    fourth.text(
        words["facts"][1], (x, end + 24 * u, w, 60 * u), round(48 * u), "#41001b", weight=600
    )
    size = round(560 * u)
    for number, share in enumerate((0.12, 0.88)):
        fourth.place(bowl(size, number + 1), (sheet.size[0] * share, sheet.size[1] - size * 0.2))
    fourth.place(bowl(round(size * 0.86), 0), (sheet.size[0] / 2, sheet.size[1] - size * 0.28))
    return [*pages, fourth, end_card(sheet, words, 0)]


def plan_film(sheet: Sheet, words: dict) -> Film:
    """The plan is drawn line by line. Then room after room disappears until the table is left."""
    theme, u = sheet.theme, sheet.unit
    x, y, w, h = sheet.area
    blank = sheet.page()
    end = blank.text(
        words["hook"], (x, y, w, h * 0.24), round(108 * u), theme["ink"], weight=900, leading=0.96
    )
    plan = Plan((x, end + 40 * u, w, y + h - end - 40 * u), len(words["rooms"]))
    full, left = sheet.page(), sheet.page()
    for page, built in ((full, True), (left, False)):
        page.image = blank.image.copy()
        page.texts = list(blank.texts)
        _draw_plan(page, sheet, plan, words, built)
    walls = plan.walls()
    lengths = [math.hypot(c - a, d - b) for a, b, c, d in walls]
    card = end_card(sheet, words, 0)
    start, drawn, filled, wipe, close = 0.5, 2.0, 2.8, 3.6, 6.2
    pause = 1.5 / len(plan.cells)

    def frame(now: float) -> Image.Image:
        if now < drawn:
            image, budget = blank.image.copy(), sum(lengths) * (now - start) / (drawn - start)
            shown = []
            for (a, b, c, d), length in zip(walls, lengths, strict=True):
                if budget <= 0:
                    break
                part = min(budget / length, 1)
                shown.append((a, b, a + (c - a) * part, b + (d - b) * part))
                budget -= length
            if shown:
                _lines(image, shown, theme["ink"], 8 * u)
            return image
        if now < filled:
            before = frame(drawn - 0.001)
            return Image.blend(before, full.image, ease((now - drawn) / (filled - drawn)))
        if now < close:
            image = full.image.copy()
            edge = 6 * u
            for number, (cx, cy, cw, ch) in enumerate(plan.cells):
                share = ease((now - wipe - number * pause) / 0.3)
                if share > 0:
                    area = (
                        round(cx - edge),
                        round(cy - edge),
                        round(cx - edge + (cw + 2 * edge) * share),
                        round(cy + ch - (0 if cy + ch >= plan.dining[1] - 1 else -edge)),
                    )
                    image.paste(left.image.crop(area), area[:2])
            return image
        return slide_up(left.image, card.image, ease((now - close) / 0.45))

    return Film(close + 3.6, frame, [full, left, card])


LAYOUTS = {
    "notes": {"static": notes_static, "carousel": notes_carousel, "video": notes_film},
    "plan": {"static": plan_static, "carousel": plan_carousel, "video": plan_film},
}
