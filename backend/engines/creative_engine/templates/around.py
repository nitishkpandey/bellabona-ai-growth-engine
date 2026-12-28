"""Stories around the office: the map without a snack bar, rain, receipts, the shared table."""

import math
import random

from PIL import Image, ImageChops, ImageDraw

from engines.creative_engine.draw import Page, bowl

from .shared import (
    Film,
    Sheet,
    brand_name,
    bubble,
    ease,
    end_card,
    footer,
    free_room,
    headline,
    open_circle,
    play,
    replace_top,
    slide_left,
    slide_up,
    small,
)

DARK, CREAM, PINK, LIME = "#043020", "#f9ffe9", "#feaccf", "#e5ffa6"


# The map without a snack bar


def _pin(page: Page, tip: tuple, size: float, color: str = DARK, dot: str = PINK) -> None:
    x, y = tip
    page.polygon(
        [(x - size * 0.4, y - size * 0.9), (x + size * 0.4, y - size * 0.9), (x, y)], color
    )
    page.shape("ellipse", (x - size / 2, y - size * 1.5, size, size), color)
    page.shape("ellipse", (x - size * 0.2, y - size * 1.2, size * 0.4, size * 0.4), dot)


def _map(page: Page, sheet: Sheet, words: dict, box: tuple, zoom: float = 1, dish: bool = False):
    """Blocks between white roads. The one in the middle is the reader's office."""
    x, y, w, h = box
    u, places = sheet.unit * zoom, words["places"]
    page.shape("rounded", box, "#ffffff", 0)
    columns, rows = (0.0, 0.31, 0.7, 1.0), (0.0, 0.33, 0.68, 1.0)
    colors = ("#dcebc0", "#cfe3d8", "#f3e6c8", "#dcebc0", "#f6d3de")
    names = iter(places)
    for number in range(9):
        row, column = divmod(number, 3)
        left, right = (x + w * share for share in columns[column : column + 2])
        top, low = (y + h * share for share in rows[row : row + 2])
        road = 13 * u
        block = (left + road, top + road, right - left - 2 * road, low - top - 2 * road)
        here = number == 4
        color = LIME if here else colors[number % 5]
        page.shape("rounded", block, color, 14 * u)
        if here:
            middle = (block[0] + block[2] / 2, block[1] + block[3] * 0.62)
            if dish:
                page.place(bowl(round(block[3] * 0.94), 0), (middle[0], block[1] + block[3] / 2))
                continue
            _pin(page, middle, min(block[3] * 0.32, 100 * u))
            label = (block[0], block[1] + block[3] * 0.66, block[2], block[3] * 0.28)
            page.text(
                words["here"],
                label,
                round(38 * u),
                DARK,
                on=color,
                weight=800,
                align="center",
                valign="middle",
                in_picture=True,
            )
            continue
        name = next(names, "")
        if not name:
            continue
        # A hall with a flat roof, then the sign.
        roof = (block[0] + block[2] * 0.12, block[1] + block[3] * 0.14)
        page.shape("rounded", (*roof, block[2] * 0.5, block[3] * 0.34), "#ffffff", 6 * u)
        page.shape("rounded", (*roof, block[2] * 0.5, block[3] * 0.08), "#9fb8a6", 4 * u)
        page.text(
            name,
            (block[0] + 14 * u, block[1] + block[3] * 0.54, block[2] - 28 * u, block[3] * 0.4),
            round(38 * u),
            DARK,
            on=color,
            weight=600,
            align="center",
            valign="middle",
            in_picture=True,
            smallest=0.75,
        )


def _search(page: Page, sheet: Sheet, box: tuple, text: str, result: str = "") -> None:
    """A search field, and below it what was found."""
    x, y, w, h = box
    u = sheet.unit
    page.shape("rounded", (x, y, w, h * (2 if result else 1)), DARK, h * 0.42)
    page.shape("rounded", (x + 7 * u, y + 7 * u, w - 14 * u, h - 14 * u), "#ffffff", h * 0.38)
    r, cx, cy = h * 0.15, x + h * 0.52, y + h * 0.47
    ring = [
        (cx + math.cos(n * math.pi / 16) * r, cy + math.sin(n * math.pi / 16) * r)
        for n in range(33)
    ]
    page.lines(ring, DARK, 7 * u)
    page.lines([(cx + r * 0.8, cy + r * 0.8), (cx + r * 1.8, cy + r * 1.8)], DARK, 9 * u)
    inner, size = (x + h, y, w - h * 1.4, h), round(h * 0.42)
    if text:
        style = {"weight": 700, "valign": "middle", "most_lines": 1}
        page.text(text, inner, size, DARK, on="#ffffff", **style)
    if result:
        below = (x + h, y + h, w - h * 1.4, h)
        page.text(result, below, size, LIME, on=DARK, weight=700, valign="middle", most_lines=1)


def _place_card(sheet: Sheet, words: dict) -> Page:
    page, width = end_card(sheet, words, 0), sheet.size[0]
    top, room = free_room(page, sheet)
    size = min(room * 0.42, width * 0.2)
    _pin(page, (width * 0.2, top + room * 0.9), size, LIME, DARK)
    return page


def map_static(sheet: Sheet, words: dict) -> Page:
    page, u, width = sheet.page(), sheet.unit, sheet.size[0]
    x, y, w, h = sheet.area
    foot = footer(page, sheet, words)
    line = f"{words['facts'][0]} {words['persona']}"
    low = foot - 114 * u
    small(page, sheet, line, (x, low, w, 90 * u), 36)
    top = low - 262 * u
    # The search field lies over two blocks, so these stay without a sign.
    places = [*words["places"][:5], "", "", *words["places"][7:]]
    _map(page, sheet, {**words, "places": places}, (-20 * u, -20 * u, width + 40 * u, top - 60 * u))
    headline(page, sheet, words["hook"], (x, top + 14 * u, w, 230 * u), 104)
    _search(page, sheet, (x, top - 218 * u, w * 0.72, 92 * u), words["search"], words["result"])
    return page


def map_carousel(sheet: Sheet, words: dict) -> list[Page]:
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    first = Page(sheet.size, LIME)
    headline(first, sheet, words["hook"], (x, y, w, h * 0.62), 106, on=LIME)
    _pin(first, (width * 0.76, height * 0.97), 210 * u)
    brand_name(first, replace_top(sheet, y + h - 62 * u), words, DARK, LIME)
    second = sheet.page()
    _map(second, sheet, words, (0, 0, width, height))
    third = Page(sheet.size, PINK)
    _search(third, sheet, (x, y + h * 0.08, w, 150 * u), words["search"], words["result"])
    headline(third, sheet, words["question"], (x, y + h * 0.5, w, h * 0.5), 124, on=PINK)
    fourth = sheet.page()
    edge = height * 0.6
    _map(fourth, sheet, {**words, "places": []}, (0, 0, width, edge), dish=True)
    end = headline(fourth, sheet, words["answer"], (x, edge + 30 * u, w, h * 0.22), 82)
    small(fourth, sheet, words["facts"][0], (x, end + 14 * u, w, 56 * u), 40)
    return [first, second, third, fourth, _place_card(sheet, words)]


def map_film(sheet: Sheet, words: dict) -> Film:
    """The camera leaves one block and shows the whole area. Then somebody searches for lunch."""
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    page = sheet.page()
    end = headline(page, sheet, words["hook"], (x, y, w, h * 0.32), 104)
    top = round(end + 40 * u)
    head = page.image.copy()
    size = (width, height - top)
    big = Page((size[0] * 2, size[1] * 2), "#ffffff")
    _map(big, sheet, words, (0, 0, *big.size), zoom=2)
    _map(page, sheet, words, (0, top, *size))
    near = big.image.resize(size, Image.Resampling.LANCZOS)
    field = (x, min(top + size[1] * 0.665, y + h - 224 * u), w, 112 * u)
    looked = sheet.page()
    looked.image, looked.texts = page.image.copy(), page.texts[:1]
    _search(looked, sheet, field, words["search"], words["result"])

    def travel(now: float) -> Image.Image:
        image, share = head.copy(), ease((now - 0.6) / 2.2)
        part = 0.42 + 0.58 * share
        wide, tall = big.size[0] * part, big.size[1] * part
        left, high = (big.size[0] - wide) * 0.05, (big.size[1] - tall) * 0.1
        view = near
        if part < 0.999:
            area = (round(left), round(high), round(left + wide), round(high + tall))
            view = big.image.resize(size, Image.Resampling.BILINEAR, box=area)
        image.paste(view, (0, top))
        return image

    def search(now: float) -> Image.Image:
        shown = sheet.page()
        shown.image = page.image.copy()
        letters = int(max(now - 0.6, 0) / 0.09)
        found = words["result"] if letters > len(words["search"]) + 5 else ""
        _search(shown, sheet, field, words["search"][:letters].strip(), found)
        return shown.image

    answer = Page(sheet.size, PINK)
    end = headline(answer, sheet, words["answer"], (x, y, w, h * 0.4), 122, on=PINK)
    small(answer, sheet, words["facts"][0], (x, end + 24 * u, w, 120 * u), 50, on=PINK)

    def served(now: float) -> Image.Image:
        shown = Page(sheet.size, PINK)
        shown.image = answer.image.copy()
        drop = (1 - ease((now - 0.4) / 0.6)) * height
        shown.place(bowl(round(width * 0.8), 0), (width / 2, height * 0.8 + drop))
        return shown.image

    parts = [(3.0, travel), (3.4, search), (2.8, served)]
    return play(parts, [page, looked, answer, _place_card(sheet, words)], _by_turns())


def _by_turns():
    """No movement between the first two parts, because the map stays the same."""

    def change(below: Image.Image, above: Image.Image, share: float) -> Image.Image:
        same = below.getpixel((5, 5)) == above.getpixel((5, 5))
        return above if same else open_circle(below, above, share)

    return change


# Rain


def _rain(size: tuple[int, int], unit: float, slant: float = 0.22) -> Image.Image:
    """Streaks that repeat in both directions, so the picture can be moved endlessly."""
    w, h = size
    layer, dice = Image.new("L", (w * 2, h * 2), 0), random.Random(8)  # noqa: S311 - a picture
    draw = ImageDraw.Draw(layer)
    for _ in range(170):
        x, y, long = dice.random() * w, dice.random() * h, dice.uniform(50, 120) * unit
        for dx in (-w, 0, w):
            for dy in (-h, 0, h):
                start = ((x + dx) * 2, (y + dy) * 2)
                stop = (start[0] - long * slant * 2, start[1] + long * 2)
                draw.line((*start, *stop), fill=150, width=round(7 * unit))
    return layer.resize(size, Image.Resampling.LANCZOS)


def _umbrella(page: Page, center: float, top: float, wide: float, scallops: bool = True) -> None:
    """Seen from the side: a dome with four panels, scallops below."""
    r, u = wide / 2, wide / 1000
    base = top + wide * 0.4

    def arc(left: float, right: float) -> list[tuple[float, float]]:
        steps = [
            -math.cos(math.acos(-left) + (math.acos(-right) - math.acos(-left)) * n / 24)
            for n in range(25)
        ]
        return [(center + r * s, base - wide * 0.4 * math.sqrt(max(1 - s * s, 0))) for s in steps]

    page.lines([(center, top - 26 * u), (center, base - 40 * u)], CREAM, 14 * u)
    page.polygon(arc(-1, 1), PINK)
    edges = (-1, -0.52, 0, 0.52, 1)
    for number, (left, right) in enumerate(zip(edges, edges[1:], strict=False)):
        if number % 2:
            tip = (center, top)
            rim = [(center + r * right, base), (center + r * left, base)]
            side = arc(left, right) if right == 1 else []
            page.polygon([tip, *side, *rim] if side else [tip, *rim], "#f789b8")
        across = r * (right - left)
        hollow = (center + r * left, base - across * 0.12, across, across * 0.24)
        if scallops:
            page.shape("ellipse", hollow, page.ground)


def _wet(image: Image.Image, rain: Image.Image, dry: Image.Image | None, now: float = 0):
    """Rain over the picture, except where the umbrella keeps it dry."""
    w, h = rain.size
    fall = round(now * h * 0.9)
    moved = ImageChops.offset(rain, -round(fall * 0.22) % w, fall % h)
    if dry:
        moved = ImageChops.multiply(moved, dry)
    image.paste(Image.new("RGB", image.size, "#8fc3b0"), (0, 0), moved)


def _shelter(size: tuple[int, int], center: float, top: float, wide: float) -> Image.Image:
    """White where rain may fall: not under the dome and not on it."""
    mask = Image.new("L", size, 255)
    draw, r, base = ImageDraw.Draw(mask), wide / 2, top + wide * 0.4
    draw.ellipse((center - r, top, center + r, top + wide * 0.8), fill=0)
    draw.rectangle((center - r, base, center + r, size[1]), fill=0)
    return mask


def _dry_card(sheet: Sheet, words: dict) -> Page:
    """One bowl that keeps dry."""
    page, width = end_card(sheet, words, None), sheet.size[0]
    top, room = free_room(page, sheet)
    wide = min(room * 1.25, width * 0.86)
    center = width * 0.94 - wide / 2
    low = max(top + wide * 0.5, top + room * 0.62)
    page.place(bowl(round(wide * 0.62), 1, PINK), (center, low + wide * 0.22))
    _umbrella(page, center, low - wide * 0.44, wide, scallops=False)
    return page


def rain_static(sheet: Sheet, words: dict) -> Page:
    """Everything that matters stands in the dry part below one umbrella."""
    page, u, (width, height) = sheet.page(), sheet.unit, sheet.size
    x, y, w, h = sheet.area
    wide, top = width * 0.92, height * 0.045
    _wet(page.image, _rain(sheet.size, u), _shelter(sheet.size, width / 2, top, wide))
    _umbrella(page, width / 2, top, wide)
    start, foot = top + wide * 0.44, footer(page, sheet, words)
    end = headline(page, sheet, words["hook"], (x, start, w, foot - start - 130 * u), 122)
    line = f"{words['answer']} {words['persona']}"
    small(page, sheet, line, (x, end + 20 * u, w, 90 * u), 36)
    return page


def _bag(page: Page, center: float, low: float, wide: float) -> None:
    """A paper bag that did not stay dry."""
    left, tall = center - wide / 2, wide * 1.2
    teeth = [(left + wide * n / 10, low - tall - (wide * 0.05 if n % 2 else 0)) for n in range(11)]
    page.shape("ellipse", (left - wide * 0.3, low - wide * 0.1, wide * 1.6, wide * 0.26), "#2f6b56")
    page.polygon([*teeth, (left + wide * 1.02, low), (left - wide * 0.02, low)], "#d3a76c")
    page.polygon(
        [teeth[8], teeth[10], (left + wide * 1.02, low), (left + wide * 0.86, low)], "#b98a4e"
    )
    wave = [
        (left + wide * n / 12, low - tall * (0.42 + 0.07 * math.sin(n * 1.3))) for n in range(13)
    ]
    page.polygon([*wave, (left + wide * 1.02, low), (left - wide * 0.02, low)], "#94683a")


def _window(page: Page, sheet: Sheet, box: tuple, rain: Image.Image, now: float = 0) -> None:
    """Rain outside, seen from a dry table."""
    x, y, w, h = (round(value) for value in box)
    u = sheet.unit
    page.shape("rounded", (x, y, w, h), DARK, 22 * u)
    glass = Image.new("RGB", rain.size, "#2b6652")
    _wet(glass, rain, None, now)
    edge = round(20 * u)
    part = glass.crop((0, 0, w - 2 * edge, h - 2 * edge))
    page.image.paste(part, (x + edge, y + edge))
    page.shape("rounded", (x + w / 2 - 9 * u, y, 18 * u, h), DARK)


def _table(page: Page, sheet: Sheet, top: float, shown: float = 3) -> None:
    width, height = sheet.size
    page.shape("rounded", (0, top, width, height - top), PINK)
    size = min((height - top) * 0.86, width * 0.31)
    for number in range(3):
        grown = ease(shown - number)
        if grown > 0.05:
            spot = (width * (0.18 + 0.32 * number), top + (height - top) * 0.46)
            page.place(bowl(round(size), number + 1).resize((round(size * grown),) * 2), spot)


def rain_carousel(sheet: Sheet, words: dict) -> list[Page]:
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    rain = _rain(sheet.size, u)
    first = sheet.page()
    wide = width * 1.24
    _wet(first.image, rain, _shelter(sheet.size, width * 0.56, -60 * u, wide))
    _umbrella(first, width * 0.56, -60 * u, wide)
    headline(first, sheet, words["hook"], (x, height * 0.47, w, h * 0.5), 106)
    second = sheet.page()
    _wet(second.image, rain, None)
    tall = h / 3 - 60 * u
    for number, thought in enumerate(words["thoughts"]):
        left = x + (w * 0.2 if number % 2 else 0)
        spot = (left, y + number * (tall + 74 * u), w * 0.8, tall)
        color = (PINK, LIME, CREAM)[number]
        bubble(second, sheet, thought, spot, color, DARK, 0.82 if number % 2 else 0.18)
    third = sheet.page()
    dry = Image.new("L", sheet.size, 255)
    ImageDraw.Draw(dry).rectangle((0, 0, width, height * 0.42), fill=0)
    _wet(third.image, rain, dry)
    headline(third, sheet, words["way"], (x, y, w, h * 0.36), 116)
    _bag(third, width * 0.5, height * 0.92, width * 0.34)
    fourth = Page(sheet.size, LIME)
    end = headline(fourth, sheet, words["answer"], (x, y, w, h * 0.3), 100, color=DARK)
    end = small(fourth, sheet, words["facts"][0], (x, end + 12 * u, w, 60 * u), 42, color=DARK)
    _window(fourth, sheet, (x, end + 30 * u, w, height * 0.7 - end), rain)
    _table(fourth, sheet, height * 0.7)
    return [first, second, third, fourth, _dry_card(sheet, words)]


def rain_film(sheet: Sheet, words: dict) -> Film:
    """The umbrella opens over the headline, three colleagues think aloud, then it is dry."""
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    rain, wide = _rain(sheet.size, u), width * 0.94
    top = y + 10 * u
    dry = _shelter(sheet.size, width / 2, top, wide)
    first = sheet.page()
    _umbrella(first, width / 2, top, wide)
    cover = first.image.copy()
    headline(first, sheet, words["hook"], (x, top + wide * 0.45, w, h * 0.45), 106)

    def storm(now: float) -> Image.Image:
        opened = ease((now - 0.4) / 0.6)
        if opened >= 1:
            image = first.image.copy()
            _wet(image, rain, dry, now)
            return image
        page = sheet.page()
        page.image = first.image.copy()
        page.image.paste(cover.crop((0, 0, width, 8)).resize((width, round(top + wide * 0.42))))
        span = wide * (0.12 + 0.88 * opened)
        shown = sheet.page()
        _umbrella(shown, width / 2, top, span)
        area = (0, 0, width, round(top + wide * 0.42))
        page.image.paste(shown.image.crop(area), area[:2])
        clear = _shelter(sheet.size, width / 2, top, span)
        ImageDraw.Draw(clear).rectangle((x * 0.8, area[3], width - x * 0.8, height), fill=0)
        _wet(page.image, rain, clear, now)
        return page.image

    tall, talk = h * 0.24, sheet.page()
    spots = [
        (x + (w * 0.16 if n % 2 else 0), y + 20 * u + n * (tall + 90 * u), w * 0.84, tall)
        for n in range(3)
    ]

    def say(page: Page, count: int) -> None:
        for number in range(count):
            color, tail = (PINK, LIME, CREAM)[number], 0.82 if number % 2 else 0.18
            bubble(page, sheet, words["thoughts"][number], spots[number], color, DARK, tail)

    say(talk, 3)

    def thoughts(now: float) -> Image.Image:
        page = sheet.page()
        _wet(page.image, rain, None, now)
        say(page, min(int((now + 0.3) / 0.75), 3))
        return page.image

    inside = Page(sheet.size, LIME)
    end = headline(inside, sheet, words["answer"], (x, y, w, h * 0.3), 112, color=DARK)
    end = small(inside, sheet, words["facts"][0], (x, end + 14 * u, w, 120 * u), 48, color=DARK)
    plain, table = inside.image.copy(), height * 0.72

    def warm(now: float) -> Image.Image:
        page = Page(sheet.size, LIME)
        page.image = plain.copy()
        _window(page, sheet, (x, end + 40 * u, w, table - end), rain, now)
        _table(page, sheet, table, (now - 0.4) / 0.3)
        return page.image

    parts = [(3.2, storm), (3.4, thoughts), (3.0, warm)]
    return play(parts, [first, talk, inside, _dry_card(sheet, words)], slide_left)


# Receipts


def _slip(size: tuple[float, float], unit: float) -> tuple[Page, Image.Image]:
    """An empty till receipt with torn edges above and below, and its outline."""
    w, h = round(size[0]), round(size[1])
    page, mask = Page((w, h), "#fffdf6"), Image.new("L", (w * 2, h * 2), 0)
    count = max(round(w / (30 * unit)), 4)
    tooth, step = 26 * unit, w * 2 / count
    top = [(n * step / 2, tooth if n % 2 else 0) for n in range(count * 2 + 1)]
    low = [(px, h * 2 - py) for px, py in top[::-1]]
    ImageDraw.Draw(mask).polygon([*top, *low], fill=255)
    return page, mask.resize((w, h), Image.Resampling.LANCZOS)


def _entries(page: Page, words: dict, box: tuple, unit: float, size: float, shown: int = 99):
    """One line for each receipt, with dots and an amount nobody can read."""
    x, y, w, h = box
    lines = [*words["receipts"], words["total"]]
    row = h / len(lines)
    for number, line in enumerate(lines[:shown]):
        last = number == len(lines) - 1
        if last:
            page.shape("rounded", (x, y + row * number, w, 5 * unit), "#41001b")
        page.text(
            line,
            (x, y + row * number, w * (0.98 if last else 0.72), row),
            round(size * unit),
            "#41001b",
            on=page.ground,
            weight=900 if last else 600,
            valign="middle",
            most_lines=1,
        )
        if not last:
            for blot in range(3):
                spot = (
                    x + w * (0.8 + 0.068 * blot),
                    y + row * (number + 0.38),
                    w * 0.055,
                    row * 0.24,
                )
                page.shape("rounded", spot, "#d9c9c9", 6 * unit)


def _receipt_card(sheet: Sheet, words: dict) -> Page:
    """The bowl, and what is left of the paper."""
    page, u, width = end_card(sheet, words, 3), sheet.unit, sheet.size[0]
    top, room = free_room(page, sheet)
    slip, mask = _slip((min(width * 0.26, room * 0.8), room * 1.1), u)
    for line in range(int(slip.size[1] / (40 * u))):
        bar = (slip.size[0] * 0.14, (60 + 40 * line) * u, slip.size[0] * (0.7 - 0.14 * (line % 3)))
        slip.shape("rounded", (*bar, 10 * u), "#d9c9c9", 4)
    page.stamp(slip, (sheet.area[0], top + room * 0.22), mask)
    return page


def receipt_static(sheet: Sheet, words: dict) -> Page:
    """The headline and the whole story are printed on one much too long receipt."""
    page, u, (width, _) = sheet.page(), sheet.unit, sheet.size
    x, y, w, h = sheet.area
    foot = footer(page, sheet, words)
    line = f"{words['answer']} {words['persona']}"
    low = foot - 118 * u
    small(page, sheet, line, (x, low, w, 90 * u), 36)
    slip, mask = _slip((w * 0.9, low - 20 * u), u)
    wide, tall = slip.size
    edge = wide * 0.08
    end = headline(
        slip, sheet, words["hook"], (edge, y, wide - 2 * edge, tall * 0.4), 92, color="#41001b"
    )
    _entries(slip, words, (edge, end + 24 * u, wide - 2 * edge, tall - end - 64 * u), u, 42)
    page.stamp(slip, (width / 2 - wide / 2, -30 * u), mask)
    return page


def _snake(page: Page, points: list[tuple[float, float]], width: float) -> None:
    """A paper band seen from above, with print on it."""
    page.lines(points, "#fffdf6", width)
    for number in range(2, len(points) - 2, 3):
        (x1, y1), (x2, y2) = points[number - 1], points[number + 1]
        long = math.hypot(x2 - x1, y2 - y1) or 1
        dx, dy = -(y2 - y1) / long * width * 0.3, (x2 - x1) / long * width * 0.3
        x, y = points[number]
        page.lines([(x - dx, y - dy), (x + dx * 0.5, y + dy * 0.5)], "#b79a9f", width * 0.045)


def _wave(sheet: Sheet, start: float, low: float, high: float) -> list[tuple[float, float]]:
    """A curve over one slide. The next slide goes on where this one ends."""
    width = sheet.size[0]
    middle, swing = (low + high) / 2, (high - low) / 2
    return [
        (
            width * (n / 60 * 1.1 - 0.05),
            middle + swing * math.sin(start + (n / 60 * 1.1 - 0.05) * 7),
        )
        for n in range(61)
    ]


def receipt_carousel(sheet: Sheet, words: dict) -> list[Page]:
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    first = sheet.page()
    headline(first, sheet, words["hook"], (x, y, w, h * 0.58), 130)
    _snake(first, _wave(sheet, 0, height * 0.79, height * 0.91), 110 * u)
    second = sheet.page()
    names = words["receipts"][:6]
    _snake(second, _wave(sheet, 7, height * 0.79, height * 0.91), 110 * u)
    for number, name in enumerate(names):
        row, column = divmod(number, 3)
        size = (w / 3 - 18 * u, (270, 320, 290, 320, 270, 305)[number] * u)
        slip, mask = _slip(size, u)
        slip.text(
            name,
            (22 * u, 40 * u, size[0] - 44 * u, 130 * u),
            round(46 * u),
            "#41001b",
            weight=800,
            leading=1.0,
            smallest=0.65,
        )
        for line in range(int((size[1] - 200 * u) / (34 * u))):
            slip.shape(
                "rounded",
                (22 * u, (180 + 34 * line) * u, size[0] * (0.7 - 0.12 * (line % 3)), 10 * u),
                "#d9c9c9",
                4,
            )
        second.stamp(slip, (x + column * w / 3 + 9 * u, y + row * 350 * u), mask)
    third = Page(sheet.size, PINK)
    headline(third, sheet, words["question"], (x, y, w, h * 0.66), 150, color="#41001b", on=PINK)
    _snake(third, _wave(sheet, 14, height * 0.79, height * 0.91), 110 * u)
    fourth = Page(sheet.size, CREAM)
    end = headline(
        fourth, sheet, words["answer"], (x, y, w, h * 0.44), 104, color="#41001b", on=CREAM
    )
    small(
        fourth,
        sheet,
        words["facts"][0],
        (x, end + 16 * u, w, 60 * u),
        44,
        color="#41001b",
        on=CREAM,
    )
    fourth.place(bowl(round(width * 0.72), 3, PINK), (width * 0.3, height * 0.9))
    fourth.place(bowl(round(width * 0.5), 1, "#e7fe65"), (width * 0.82, height * 0.86))
    return [first, second, third, fourth, _receipt_card(sheet, words)]


def receipt_film(sheet: Sheet, words: dict) -> Film:
    """The till prints and prints. Then the paper is torn off."""
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    page = sheet.page()
    end = headline(page, sheet, words["hook"], (x, y, w, h * 0.42), 104)
    head = page.image.copy()
    slot = end + 50 * u
    size = (w * 0.86, height - slot + 30 * u)
    slip, mask = _slip(size, u)
    edge, count = size[0] * 0.08, len(words["receipts"]) + 1
    row = (size[1] - 110 * u) / count
    _entries(slip, words, (edge, 40 * u, size[0] - 2 * edge, row * count), u, 54)
    left, tooth = (width - size[0]) / 2, round(20 * u)

    def till(target: Page) -> None:
        target.shape("rounded", (x, slot - 24 * u, w, 48 * u), PINK, 24 * u)
        target.shape(
            "rounded", (left - 10 * u, slot - 6 * u, size[0] + 20 * u, 12 * u), "#41001b", 6 * u
        )

    page.stamp(slip, (left, slot), mask)
    till(page)

    def prints(now: float) -> Image.Image:
        shown = sheet.page()
        shown.image = head.copy()
        step, share = divmod(max(now - 0.4, 0) / 0.42, 1)
        out = min((step + ease(share * 2)) / count, 1)
        torn = max(now - 0.4 - 0.42 * count - 0.7, 0) / 0.4
        tall = round(size[1] * out)
        if tall > tooth:
            part, shape = slip.image.copy(), mask.copy()
            edge_box = (0, slip.size[1] - tooth, *slip.size)
            shape.paste(0, (0, tall, *slip.size))
            shape.paste(mask.crop(edge_box), (0, tall - tooth))
            spot = (round(left), round(slot + torn**2 * height))
            shown.image.paste(part, spot, shape)
        till(shown)
        return shown.image

    ask = Page(sheet.size, PINK)
    style = {"color": "#41001b", "on": PINK}
    end = headline(ask, sheet, words["question"], (x, y, w, h * 0.4), 128, **style)
    end = headline(
        ask, sheet, words["answer"], (x, end + 50 * u, w, h * 0.3), 66, weight=700, **style
    )

    def answer(now: float) -> Image.Image:
        shown = Page(sheet.size, PINK)
        shown.image = ask.image.copy()
        roll = 1 - ease((now - 0.5) / 0.7)
        dish = bowl(round(width * 0.82), 3, "#e7fe65")
        turned = dish.rotate(roll * 200, Image.Resampling.BILINEAR)
        shown.place(turned, (width * (0.5 + roll * 1.1), height * 0.79))
        return shown.image

    parts = [(1.6 + 0.42 * count, prints), (3.4, answer)]
    return play(parts, [page, ask, _receipt_card(sheet, words)], slide_up)


# One table


def _around(sheet: Sheet, center: tuple, reach: tuple, turn: float = 0) -> list[tuple]:
    return [
        (
            center[0] + math.cos(math.radians(225 + 90 * n + turn)) * reach[0] * math.sqrt(2),
            center[1] + math.sin(math.radians(225 + 90 * n + turn)) * reach[1] * math.sqrt(2),
        )
        for n in range(4)
    ]


def _wish(page: Page, sheet: Sheet, text: str, center: tuple, wide: float, number: int) -> None:
    """A small sign in front of a bowl."""
    u = sheet.unit
    color, ink = ((DARK, LIME), ("#e7fe65", DARK), ("#41001b", PINK), (CREAM, DARK))[number % 4]
    box = (center[0] - wide / 2, center[1] - 38 * u, wide, 76 * u)
    page.shape("rounded", box, color, 38 * u)
    page.text(
        text,
        (box[0] + 22 * u, box[1], wide - 44 * u, box[3]),
        round(40 * u),
        ink,
        on=color,
        weight=700,
        align="center",
        valign="middle",
        most_lines=1,
        smallest=0.65,
        in_picture=True,
    )


def _shared_card(sheet: Sheet, words: dict) -> Page:
    """All four bowls on the edge of the table."""
    page, width = end_card(sheet, words, None), sheet.size[0]
    top, room = free_room(page, sheet)
    page.shape("rounded", (0, top + room * 0.45, width, room), "#41001b")
    size = min(room * 0.9, width * 0.25)
    for number in range(4):
        spot = (width * (0.125 + 0.25 * number), top + room * 0.52)
        page.place(bowl(round(size * 0.94), number), spot)
    return page


def table_static(sheet: Sheet, words: dict) -> Page:
    """From above: the table fills the ad, the headline lies between the bowls."""
    page, u, width = sheet.page(), sheet.unit, sheet.size[0]
    x, y, w, h = sheet.area
    foot = footer(page, sheet, words)
    low = foot - 114 * u
    small(page, sheet, f"{words['answer']} {words['persona']}", (x, low, w, 90 * u), 36)
    edge = low - 34 * u
    page.shape("ellipse", (-width * 0.12, edge - width * 1.24, width * 1.24, width * 1.24), PINK)
    size = min(width * 0.36, (edge - 230 * u) / 2 * 0.92)
    rows = (size * 0.5, edge - size * 0.56)
    spots = [(width * (0.23 + 0.54 * (n % 2)), rows[n // 2]) for n in range(4)]
    for number, spot in enumerate(spots):
        page.place(bowl(round(size), number), spot)
        sign = (spot[0], spot[1] + size * 0.4)
        _wish(page, sheet, words["wishes"][number], sign, w * 0.42, number)
    top = rows[0] + size * 0.4 + 44 * u
    space = (x, top, w, rows[1] - size * 0.5 - top)
    style = {"on": PINK, "align": "center", "valign": "middle"}
    headline(page, sheet, words["hook"], space, 100, **style)
    return page


def table_carousel(sheet: Sheet, words: dict) -> list[Page]:
    """The whole table first, then one table that runs over two slides."""
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    first = sheet.page()
    headline(first, sheet, words["hook"], (x, y, w, h * 0.5), 146)
    first.shape("rounded", (x, height * 0.58, w, height * 0.34), PINK, 90 * u)
    for number in range(4):
        spot = (x + w * (0.14 + 0.24 * number), height * 0.75)
        first.place(bowl(round(w * 0.22), number), spot)
    pages = [first]
    for pair in (0, 1):
        page = sheet.page()
        right = width if pair == 0 else width - x
        page.shape("rounded", (-100 * u, height * 0.1, right + 100 * u, height * 0.8), PINK, 90 * u)
        if pair == 0:
            page.shape("rounded", (width * 0.5, height * 0.1, width * 0.6, height * 0.8), PINK)
        for seat in (0, 1):
            number, across = pair * 2 + seat, width * (0.27 + 0.46 * seat)
            down = height * (0.36 if seat == 0 else 0.6)
            page.place(bowl(round(width * 0.45), number), (across, down))
            sign = (across, down + width * 0.27)
            _wish(page, sheet, words["wishes"][number], sign, width * 0.42, number)
        pages.append(page)
    fourth = Page(sheet.size, DARK)
    end = headline(fourth, sheet, words["answer"], (x, y, w, h * 0.5), 136, color=LIME)
    small(fourth, sheet, words["facts"][0], (x, end + 20 * u, w, 60 * u), 48, color=CREAM)
    for number in range(4):
        spot = (width * (0.11 + 0.26 * number), height * 0.87)
        fourth.place(bowl(round(width * 0.27), number), spot)
    return [*pages, fourth, _shared_card(sheet, words)]


def table_film(sheet: Sheet, words: dict) -> Film:
    """Four bowls come from four sides, find their seat, and the table turns once."""
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    page = sheet.page()
    end = headline(page, sheet, words["hook"], (x, y, w, h * 0.24), 112)
    blank = page.image.copy()
    room = height - end - 60 * u
    wide = min(width * 0.98, room)
    center = (width / 2, end + 40 * u + room / 2)
    size = round(wide * 0.36)
    round_one = (center[0] - wide / 2, center[1] - wide / 2, wide, wide)
    page.shape("ellipse", round_one, PINK)
    seats = _around(sheet, center, (wide * 0.225, wide * 0.225))
    for number, seat in enumerate(seats):
        page.place(bowl(size, number), seat)
        sign = (seat[0], seat[1] + size * 0.44)
        _wish(page, sheet, words["wishes"][number], sign, wide * 0.42, number)

    def meet(now: float) -> Image.Image:
        shown = sheet.page()
        shown.image = blank.copy()
        shown.shape("ellipse", round_one, PINK)
        turn = 90 * ease((now - 1.6) / 1.2) - 90
        for number, seat in enumerate(_around(sheet, center, (wide * 0.225,) * 2, turn)):
            away = 1 - ease((now - 0.2 - 0.2 * number) / 0.6)
            dx, dy = (seat[0] - center[0]) * 4 * away, (seat[1] - center[1]) * 4 * away
            shown.place(bowl(size, number), (seat[0] + dx, seat[1] + dy))
        for number, seat in enumerate(seats):
            if now > 2.9 + 0.35 * number:
                sign = (seat[0], seat[1] + size * 0.44)
                _wish(shown, sheet, words["wishes"][number], sign, wide * 0.42, number)
        return shown.image

    calm = Page(sheet.size, DARK)
    end = headline(calm, sheet, words["answer"], (x, y, w, h * 0.5), 142, color=LIME)
    small(calm, sheet, words["facts"][0], (x, end + 24 * u, w, 120 * u), 52, color=CREAM)

    def together(now: float) -> Image.Image:
        shown = Page(sheet.size, DARK)
        shown.image = calm.image.copy()
        near = ease((now - 0.3) / 0.8)
        for number in range(4):
            across = 0.5 + (number - 1.5) * (0.9 - 0.65 * near)
            shown.place(bowl(round(width * 0.27), number), (width * across, height * 0.84))
        return shown.image

    parts = [(5.6, meet), (2.8, together)]
    return play(parts, [page, calm, _shared_card(sheet, words)], open_circle)


AROUND = {
    "map": {"static": map_static, "carousel": map_carousel, "video": map_film},
    "rain": {"static": rain_static, "carousel": rain_carousel, "video": rain_film},
    "receipt": {"static": receipt_static, "carousel": receipt_carousel, "video": receipt_film},
    "table": {"static": table_static, "carousel": table_carousel, "video": table_film},
}
