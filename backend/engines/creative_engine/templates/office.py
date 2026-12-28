"""Stories inside the office: the microwave queue, moving boxes, the lonely fruit, the calendar."""

import math
from functools import lru_cache

from PIL import Image, ImageDraw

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

DARK, STEEL, GLOW = "#1d2723", "#d5dccb", "#ffc861"
BOXES = ["#ff8a5c", "#fff3c4", "#7fc4b2", "#f7a8c8", "#b9a4e6"]
CARD, CARD_DARK, TAPE = "#cf9f66", "#a87843", "#ead0a0"


# The microwave queue


def _microwave(page: Page, box: tuple, clock: str, lit: bool = True) -> None:
    x, y, w, h = box
    for foot in (0.1, 0.82):
        page.shape("rounded", (x + w * foot, y + h * 0.95, w * 0.08, h * 0.08), DARK, 4)
    page.shape("rounded", (x, y, w, h * 0.97), STEEL, w * 0.035)
    page.shape("rounded", (x + w * 0.04, y + h * 0.09, w * 0.6, h * 0.79), DARK, w * 0.025)
    glass = (x + w * 0.08, y + h * 0.17, w * 0.52, h * 0.63)
    page.shape("rounded", glass, GLOW if lit else "#3b4a43", w * 0.015)
    page.shape("ellipse", (x + w * 0.14, y + h * 0.66, w * 0.4, h * 0.1), "#e09a2d")
    page.shape("rounded", (x + w * 0.23, y + h * 0.42, w * 0.22, h * 0.28), BOXES[0], w * 0.015)
    page.shape("rounded", (x + w * 0.21, y + h * 0.37, w * 0.26, h * 0.08), "#ffffff", w * 0.01)
    page.shape("rounded", (x + w * 0.61, y + h * 0.16, w * 0.022, h * 0.65), "#8c9a8e", w * 0.01)
    screen = (x + w * 0.68, y + h * 0.1, w * 0.27, h * 0.2)
    page.shape("rounded", screen, DARK, w * 0.012)
    page.text(
        clock,
        (screen[0], screen[1], screen[2], screen[3]),
        round(h * 0.15),
        "#e7fe65",
        on=DARK,
        weight=700,
        align="center",
        valign="middle",
        in_picture=True,
    )
    for number in range(9):
        left = x + w * (0.69 + 0.09 * (number % 3))
        top = y + h * (0.37 + 0.14 * (number // 3))
        page.shape("rounded", (left, top, w * 0.07, h * 0.09), "#aab8a8", w * 0.01)


def _lunch_box(page: Page, box: tuple, name: str, number: int) -> None:
    x, y, w, h = box
    color = BOXES[number % len(BOXES)]
    page.shape("rounded", (x + w * 0.03, y + h * 0.16, w * 0.94, h * 0.84), color, h * 0.16)
    page.shape("rounded", (x, y, w, h * 0.24), "#ffffff", h * 0.08)
    if not name:
        return
    page.text(
        name,
        (x + w * 0.1, y + h * 0.3, w * 0.8, h * 0.6),
        round(h * 0.34),
        "#1b2f6b",
        on=color,
        face="Caveat.ttf",
        weight=700,
        leading=0.95,
        align="center",
        valign="middle",
        in_picture=True,
        smallest=0.5,
    )


def _shelf(page: Page, sheet: Sheet, top: float, left: float = 0, right: float = 1) -> None:
    width = sheet.size[0]
    box = (width * left, top, width * (right - left), 22 * sheet.unit)
    page.shape("rounded", box, sheet.theme["ink"], 0)


def queue_static(sheet: Sheet, words: dict) -> Page:
    """Two shelves: the queue starts below and turns towards the microwave."""
    page, u, (width, _) = sheet.page(), sheet.unit, sheet.size
    x, y, w, h = sheet.area
    end = headline(page, sheet, words["hook"], (x, y, w, h * 0.3), 116)
    foot = footer(page, sheet, words)
    line = f"{words['facts'][0]} {words['persona']}"
    low = foot - 120 * u
    small(page, sheet, line, (x, low, w, 90 * u), 36)
    row = (low - 30 * u - end - 40 * u) / 2
    first, second = end + 30 * u + row, end + 40 * u + 2 * row - 34 * u
    wide = min(w * 0.6, row * 1.55)
    _microwave(page, (width - x - wide, first - row * 0.92, wide, row * 0.9), words["clock"])
    tall = min(row * 0.66, 230 * u)
    _lunch_box(page, (x, first - tall, w - wide - 36 * u, tall), words["queue"][0], 1)
    _shelf(page, sheet, first)
    size = (w - 40 * u) / 3
    for number in range(3):
        spot = (x + number * (size + 20 * u), second - tall, size, tall)
        _lunch_box(page, spot, words["queue"][number + 1], number + 2)
    _shelf(page, sheet, second)
    return page


def queue_carousel(sheet: Sheet, words: dict) -> list[Page]:
    """The counter runs on from slide to slide, and so does the queue."""
    theme, u, (width, height) = sheet.theme, sheet.unit, sheet.size
    x, y, w, h = sheet.area
    counter = height * 0.86
    first = sheet.page()
    headline(first, sheet, words["hook"], (x, y, w, h * 0.4), 120)
    tall = 440 * u
    _microwave(first, (x, counter - tall, tall * 1.6, tall), words["clock"])
    _lunch_box(first, (x + tall * 1.6 + 30 * u, counter - 190 * u, 210 * u, 190 * u), "", 1)
    _shelf(first, sheet, counter)
    second, names, size = sheet.page(), words["queue"], (w - 40 * u) / 2
    headline(second, sheet, words["wait"], (x, y, w, h * 0.24), 104)
    for number, name in enumerate(names[:4]):
        across, up = number % 2, number // 2
        spot = (x + across * (size + 40 * u), counter - 236 * u * (up + 1), size, 230 * u)
        _lunch_box(second, spot, name, number)
    _shelf(second, sheet, counter)
    third = Page(sheet.size, theme["button"])
    headline(third, sheet, words["question"], (x, y, w, h), 156, color=theme["button_ink"])
    fourth = Page(sheet.size, "#f9ffe9")
    end = headline(fourth, sheet, words["facts"][0], (x, y, w, h * 0.4), 112, on="#f9ffe9")
    small(fourth, sheet, words["facts"][1], (x, end + 16 * u, w, 70 * u), 44, on="#f9ffe9")
    for number in range(3):
        spot = (width * (0.18 + 0.32 * number), counter - 150 * u)
        fourth.place(bowl(round(330 * u), number), spot)
    _shelf(fourth, sheet, counter + 40 * u)
    return [first, second, third, fourth, end_card(sheet, words, 1)]


def _later(clock: str, minutes: int) -> str:
    """The clock of the microwave runs on. Any other text on its screen stays."""
    hours, _, rest = clock.partition(":")
    if not (hours.isdigit() and rest.isdigit()):
        return clock
    total = int(hours) * 60 + int(rest) + minutes
    return f"{total // 60 % 24:02d}:{total % 60:02d}"


def queue_film(sheet: Sheet, words: dict) -> Film:
    """The boxes move up one by one. The clock runs, the queue never gets shorter."""
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    blank, names = sheet.page(), words["queue"]
    end = headline(blank, sheet, words["hook"], (x, y, w, h * 0.42), 120)
    tall = min(470 * u, (height - end) * 0.42)
    shelf, belt = end + 60 * u + tall, min(end + 60 * u + tall + 430 * u, height * 0.96)
    pitch, size, step = 420 * u, 390 * u, 0.95
    deep = min(280 * u, (belt - shelf) * 0.75)

    def draw(now: float, page: Page, count: int = 5) -> Page:
        turn, share = divmod(now / step, 1)
        moved = turn + ease(max(share - 0.35, 0) / 0.65)
        shake = math.sin(now * 40) * 3 * u if share < 0.35 else 0
        spot = ((width - tall * 1.6) / 2 + shake, shelf - tall, tall * 1.6, tall)
        _microwave(page, spot, _later(words["clock"], int(turn) * 7), share < 0.6)
        _shelf(page, sheet, shelf)
        for number in range(int(moved), int(moved) + count):
            left = x + (number - moved) * pitch
            if left > -size:
                name = names[number % len(names)]
                _lunch_box(page, (left, belt - deep, size, deep), name, number)
        _shelf(page, sheet, belt)
        return page

    def queue(now: float) -> Image.Image:
        page = sheet.page()
        page.image = blank.image.copy()
        return draw(now, page).image

    still = sheet.page()
    headline(still, sheet, words["hook"], (x, y, w, h * 0.42), 120)
    draw(0, still, count=2)  # Without the boxes that the edge cuts off.
    ask, dish = Page(sheet.size, sheet.theme["button"]), bowl(round(width * 0.8), 1)
    ink = sheet.theme["button_ink"]
    end = headline(ask, sheet, words["question"], (x, y, w, h * 0.62), 136, color=ink)
    small(ask, sheet, words["facts"][0], (x, end + 30 * u, w, 120 * u), 54, color="#f9ffe9")
    low = height - width * 0.24

    def question(now: float) -> Image.Image:
        page = Page(sheet.size, ask.ground)
        page.image = ask.image.copy()
        page.place(dish, (width / 2, low + (1 - ease((now - 0.5) / 0.6)) * width))
        return page.image

    card = end_card(sheet, words, 1)
    return play([(step * 5, queue), (3.2, question)], [still, ask, card], slide_left)


# Moving boxes


def _carton(name: str, size: tuple[float, float], unit: float, open_top: bool = False) -> Page:
    """The front of a moving box with its label."""
    w, h = round(size[0]), round(size[1])
    page = Page((w, h), CARD)
    page.shape("rounded", (0, h - 10 * unit, w, 10 * unit), CARD_DARK)
    if not open_top:
        page.shape("rounded", (w * 0.42, 0, w * 0.16, h * 0.34), TAPE)
        page.shape("rounded", (0, 0, w, 7 * unit), CARD_DARK)
    if not name:
        return page
    label = (w * 0.07, h * 0.4, w * 0.86, h * 0.46)
    page.shape("rounded", label, "#fffdf2", 6 * unit)
    page.text(
        name,
        (label[0] + w * 0.03, label[1], label[2] - w * 0.06, label[3]),
        round(min(h * 0.36, 90 * unit)),
        "#1b2f6b",
        on="#fffdf2",
        face="Caveat.ttf",
        weight=700,
        align="center",
        valign="middle",
        most_lines=1,
        smallest=0.5,
    )
    return page


def _open_carton(page: Page, name: str, box: tuple, unit: float) -> None:
    """An open box: flaps to both sides and a dark, empty inside."""
    x, y, w, h = box
    lid = h * 0.3
    page.polygon([(x, y), (x + w, y), (x + w * 0.9, y - lid), (x + w * 0.1, y - lid)], "#5b3d1f")
    page.polygon([(x, y), (x + w * 0.1, y - lid), (x - w * 0.12, y - lid * 1.3)], TAPE)
    page.polygon([(x + w, y), (x + w * 0.9, y - lid), (x + w * 1.12, y - lid * 1.3)], TAPE)
    page.stamp(_carton(name, (w, h), unit, open_top=True), (x, y))


def _tower(names: list[str], box: tuple, unit: float) -> list[tuple[Page, tuple[float, float]]]:
    """Boxes from the floor upwards, never quite straight."""
    x, y, w, h = box
    tall = h / len(names)
    shifts = (0.02, 0.11, 0.0, 0.08, 0.03, 0.1)
    wide = w * 0.88
    return [
        (
            _carton(name, (wide, tall - 5 * unit), unit),
            (x + w * shifts[number % 6], y + h - tall * (number + 1)),
        )
        for number, name in enumerate(names)
    ]


def _packed_card(sheet: Sheet, words: dict) -> Page:
    page, u, width = end_card(sheet, words, None), sheet.unit, sheet.size[0]
    top, room = free_room(page, sheet)
    size, wide = min(room * 0.75, width * 0.42), min(room * 1.6, width * 0.86)
    left, edge = width * 0.94 - wide, top + max(size * 0.62, room * 0.4)
    for number in range(3):
        spot = (left + wide * (0.2 + 0.3 * number), edge + size * 0.04)
        page.place(bowl(round(size), number), spot)
    page.stamp(_carton("", (wide, sheet.size[1] - edge + 9), u, open_top=True), (left, edge))
    return page


def boxes_static(sheet: Sheet, words: dict) -> Page:
    """A full tower on the right, the text beside it, and the one empty box below."""
    page, u = sheet.page(), sheet.unit
    x, y, w, h = sheet.area
    foot = footer(page, sheet, words)
    floor = foot - 40 * u
    for part, spot in _tower(words["boxes"], (x + w * 0.52, 0, w * 0.52, floor), u):
        page.stamp(part, spot)
    high = min(h * 0.5, floor - y - 520 * u)  # The text and the empty box need the rest.
    end = headline(page, sheet, words["hook"], (x, y, w * 0.49, high), 122, smallest=0.5)
    line = f"{words['facts'][0]} {words['persona']}"
    small(page, sheet, line, (x, end + 22 * u, w * 0.47, 220 * u), 36)
    page_box = (x + 40 * u, floor - 190 * u, w * 0.36, 190 * u)
    _open_carton(page, words["lunch"], page_box, u)
    return page


def boxes_carousel(sheet: Sheet, words: dict) -> list[Page]:
    theme, u, (width, height) = sheet.theme, sheet.unit, sheet.size
    x, y, w, h = sheet.area
    first = Page(sheet.size, CARD)  # The slide itself is a closed box.
    first.shape("rounded", (width * 0.41, 0, width * 0.18, height * 0.2), TAPE)
    first.shape("rounded", (0, 0, width, 14 * u), CARD_DARK)
    label = (x, height * 0.26, w, height * 0.5)
    first.shape("rounded", label, "#fffdf2", 16 * u)
    first.text(
        words["hook"],
        (x + 50 * u, label[1] + 30 * u, w - 100 * u, label[3] - 60 * u),
        round(150 * u),
        "#043020",
        on="#fffdf2",
        weight=900,
        leading=0.96,
        valign="middle",
    )
    brand_name(first, replace_top(sheet, y + h - 62 * u), words, "#241200", CARD)
    second = sheet.page()
    for part, spot in _tower(words["boxes"], (x + w * 0.4, 0, w * 0.6, height), u):
        second.stamp(part, spot)
    headline(second, sheet, words["question"], (x, y, w * 0.37, h), 92, valign="bottom")
    third = Page(sheet.size, theme["button"])
    headline(third, sheet, words["missing"], (x, y, w, h * 0.3), 124, color=theme["button_ink"])
    _open_carton(third, words["lunch"], (width * 0.2, height * 0.62, width * 0.6, 420 * u), u)
    fourth = sheet.page(panel=True)
    ink = {"color": theme["panel_ink"], "on": theme["panel"]}
    end = headline(fourth, sheet, words["answer"], (x, y, w, h * 0.36), 96, **ink)
    small(fourth, sheet, words["facts"][0], (x, end + 16 * u, w, 120 * u), 44, **ink)
    for number in range(3):
        spot = (width * (0.3 + 0.2 * number), height * (0.72 - 0.05 * (number % 2)))
        fourth.place(bowl(round(330 * u), number), spot)
    front = _carton(words["lunch"], (width * 0.7, 300 * u), u, open_top=True)
    fourth.stamp(front, (width * 0.15, height * 0.75))
    return [first, second, third, fourth, _packed_card(sheet, words)]


def boxes_film(sheet: Sheet, words: dict) -> Film:
    """Box after box lands on the pile. The last one is open, and there is nothing in it."""
    u, (width, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    wall = sheet.page()
    end = headline(wall, sheet, words["hook"], (x, y, w, h * 0.34), 128)
    blank = wall.image.copy()
    floor = height * 0.97
    parts = _tower(words["boxes"], (x, end + 60 * u, w, floor - end - 60 * u), u)
    for part, spot in parts:
        wall.stamp(part, spot)

    def pile(now: float) -> Image.Image:
        page = sheet.page()
        page.image = blank.copy()
        for number, (part, spot) in enumerate(parts):
            age = (now - 0.35 - number * 0.45) / 0.3
            if age > 0:
                fall = (1 - min(age, 1) ** 2) * (spot[1] + part.size[1])
                page.stamp(part, (spot[0], spot[1] - fall))
        page.image.paste(blank.crop((0, 0, width, end + 20)))  # They fall behind the headline.
        return page.image

    theme = sheet.theme
    empty = Page(sheet.size, theme["button"])
    end = headline(
        empty, sheet, words["missing"], (x, y, w, h * 0.3), 128, color=theme["button_ink"]
    )
    box = (width * 0.17, end + 640 * u, width * 0.66, 420 * u)
    small(empty, sheet, words["answer"], (x, end + 24 * u, w, 150 * u), 50, color="#f9ffe9")
    before = empty.image.copy()
    _open_carton(empty, words["lunch"], box, u)
    front = _carton(words["lunch"], box[2:], u, open_top=True)

    def opened(now: float) -> Image.Image:
        page = Page(sheet.size, empty.ground)
        page.image = before.copy()
        _open_carton(page, words["lunch"], box, u)
        for number in range(3):
            rise = ease((now - 1.3 - 0.15 * number) / 0.5)
            if rise > 0:
                spot = (width * (0.32 + 0.18 * number), box[1] + (190 - 270 * rise) * u)
                page.place(bowl(round(330 * u), number), spot)
        page.stamp(front, box[:2])
        return page.image

    seconds = 1.6 + 0.45 * len(parts)
    card = _packed_card(sheet, words)
    return play([(seconds, pile), (3.6, opened)], [wall, empty, card], slide_up)


# The lonely fruit


@lru_cache(maxsize=8)
def banana(size: int, turn: int = 0) -> Image.Image:
    big = size * 2
    picture = Image.new("RGBA", (big, big))
    draw = ImageDraw.Draw(picture)

    def curve(bend: float, depth: float) -> list[tuple[float, float]]:
        steps = [n / 40 for n in range(41)]
        return [
            (big * (0.08 + 0.84 * s), big * (bend + depth * (1 - (2 * s - 1) ** 2))) for s in steps
        ]

    draw.polygon(curve(0.3, 0.42) + curve(0.27, 0.17)[::-1], fill="#ffd83d")
    draw.polygon(curve(0.3, 0.42) + curve(0.29, 0.33)[::-1], fill="#f0b81f")
    draw.line(curve(0.28, 0.25), fill="#e0a512", width=round(big * 0.008))
    draw.polygon(
        [
            (big * 0.05, big * 0.2),
            (big * 0.1, big * 0.18),
            (big * 0.13, big * 0.31),
            (big * 0.07, big * 0.31),
        ],
        fill="#7a5a1b",
    )
    draw.ellipse((big * 0.89, big * 0.265, big * 0.94, big * 0.315), fill="#5d4312")
    for across, down, r in ((0.35, 0.53, 0.012), (0.42, 0.56, 0.008), (0.63, 0.54, 0.014)):
        at = (big * (across - r), big * (down - r), big * (across + r), big * (down + r))
        draw.ellipse(at, fill="#b98a1c")
    small_one = picture.resize((size, size), Image.Resampling.LANCZOS)
    return small_one.rotate(turn, Image.Resampling.BICUBIC, expand=True)


def _plate(page: Page, center: tuple[float, float], wide: float) -> None:
    x, y = center
    page.shape("ellipse", (x - wide / 2, y - wide * 0.13, wide, wide * 0.26), "#ffffff")
    page.shape("ellipse", (x - wide * 0.36, y - wide * 0.085, wide * 0.72, wide * 0.17), "#e9e4da")


def _advert(page: Page, sheet: Sheet, words: dict, box: tuple, ticked: float) -> None:
    """A job advert with its list of benefits. The last line is the fruit."""
    x, y, w, h = box
    u, lines = sheet.unit, words["perks"]
    page.shape("rounded", box, "#fffdf6", 24 * u)
    row = h * 0.94 / (len(lines) + 1)
    page.text(
        words["advert"],
        (x + w * 0.07, y + h * 0.03, w * 0.86, row),
        round(row * 0.46),
        "#41001b",
        on="#fffdf6",
        weight=900,
        valign="middle",
        most_lines=1,
    )
    for number, line in enumerate(lines):
        top = y + h * 0.03 + row * (number + 1)
        page.shape("rounded", (x + w * 0.07, top, w * 0.86, 3 * u), "#e2d8cc")
        side = row * 0.44
        mark = (x + w * 0.07, top + (row - side) / 2)
        page.shape("rounded", (*mark, side, side), "#e5ffa6", side * 0.25)
        if number < ticked:
            hook = [(0.22, 0.52), (0.42, 0.74), (0.8, 0.26)]
            points = [(mark[0] + side * a, mark[1] + side * b) for a, b in hook]
            page.lines(points, "#043020", side * 0.13)
        page.text(
            line,
            (x + w * 0.09 + side * 1.35, top, w * 0.84 - side * 1.35, row),
            round(row * 0.4),
            "#41001b",
            on="#fffdf6",
            weight=600,
            valign="middle",
            most_lines=1,
        )


def _fruit_card(sheet: Sheet, words: dict) -> Page:
    """The bowl takes the place, the banana moves aside."""
    page, width = end_card(sheet, words, 2), sheet.size[0]
    top, room = free_room(page, sheet)
    size = min(room * 1.1, width * 0.4)
    page.place(banana(round(size), 10), (width * 0.25, top + room * 0.62))
    return page


def fruit_static(sheet: Sheet, words: dict) -> Page:
    """A poster with a single banana, far too much space and one small label."""
    page, u, (width, _) = sheet.page(), sheet.unit, sheet.size
    x, y, w, h = sheet.area
    end = headline(page, sheet, words["hook"], (x, y, w, h * 0.32), 112)
    foot = footer(page, sheet, words)
    line = f"{words['answer']} {words['persona']}"
    small(page, sheet, line, (x, foot - 116 * u, w, 90 * u), 36)
    space = foot - 140 * u - end
    middle = end + space * 0.72
    _plate(page, (width * 0.44, middle), min(w * 0.74, space * 1.7))
    size = round(min(w * 0.72, space * 1.25))
    page.place(banana(size, 6), (width * 0.44, middle - size * 0.16))
    tag = (width * 0.7, end + space * 0.2, x + w - width * 0.7, 120 * u)
    page.shape("rounded", tag, sheet.theme["rim"], 12 * u)
    page.text(
        words["tag"],
        (tag[0] + 20 * u, tag[1], tag[2] - 40 * u, tag[3]),
        round(38 * u),
        "#41001b",
        on=sheet.theme["rim"],
        weight=700,
        valign="middle",
    )
    return page


def fruit_carousel(sheet: Sheet, words: dict) -> list[Page]:
    theme, u, (width, height) = sheet.theme, sheet.unit, sheet.size
    x, y, w, h = sheet.area
    first = sheet.page()
    headline(first, sheet, words["hook"], (x, y, w, h * 0.42), 116)
    first.place(banana(round(width * 0.96), 14), (width * 0.55, height * 0.79))
    second = Page(sheet.size, theme["rim"])
    _advert(second, sheet, words, (x, y, w, h), len(words["perks"]))
    third = sheet.page()
    bubble(third, sheet, words["question"], (x, y + 20 * u, w, h * 0.5), "#41001b", "#feaccf", 0.7)
    _plate(third, (width * 0.6, height * 0.84), width * 0.56)
    third.place(banana(round(width * 0.46), 6), (width * 0.6, height * 0.775))
    fourth = Page(sheet.size, "#f9ffe9")
    fourth.place(bowl(round(width * 0.95), 2, "#feaccf"), (width * 0.62, height * 0.9))
    end = headline(fourth, sheet, words["answer"], (x, y, w, h * 0.32), 98, on="#f9ffe9")
    small(fourth, sheet, words["facts"][0], (x, end + 12 * u, w, 56 * u), 42, on="#f9ffe9")
    return [first, second, third, fourth, _fruit_card(sheet, words)]


def fruit_film(sheet: Sheet, words: dict) -> Film:
    """The advert is ticked off line by line, a banana drops in, then somebody asks."""
    theme, u, (width, height) = sheet.theme, sheet.unit, sheet.size
    x, y, w, h = sheet.area
    head = sheet.page()
    end = headline(head, sheet, words["hook"], (x, y, w, h * 0.3), 112)
    blank = head.image.copy()
    box = (x, end + 40 * u, w, y + h - end - 40 * u)
    count = len(words["perks"])
    _advert(head, sheet, words, box, count)
    states = []
    for ticked in range(count + 1):
        page = sheet.page()
        page.image = blank.copy()
        _advert(page, sheet, words, box, ticked)
        states.append(page)
    size = round(width * 0.5)

    def advert(now: float) -> Image.Image:
        ticked = min(max(int((now - 0.4) / 0.42), 0), count)
        page = sheet.page()
        page.image = states[ticked].image.copy()
        age = now - 0.4 - 0.42 * count
        if age > 0:
            bounce = abs(math.cos(min(age / 0.7, 1) * math.pi * 1.5)) * (1 - min(age / 0.7, 1))
            floor = box[1] + box[3] - size * 0.25
            page.place(banana(size, 6), (width * 0.72, floor - bounce * height * 0.6))
        return page.image

    ask = sheet.page()
    talk = (x, y + 10 * u, w, h * 0.42)
    bubble(ask, sheet, words["question"], talk, theme["panel"], theme["panel_ink"], 0.3)
    small(ask, sheet, words["answer"], (x, y + h * 0.5, w, 130 * u), 56)
    ground, low = ask.image.copy(), height * 0.8

    def question(now: float) -> Image.Image:
        page = sheet.page()
        page.image = ground.copy()
        swap = ease((now - 1.2) / 0.6)
        _plate(page, (width / 2, low), width * 0.7 * (1 - swap * 0.4))
        page.place(banana(size, 6), (width * (0.5 + swap * 1.1), low - size * 0.16))
        page.place(bowl(round(width * 0.62), 2), (width * (0.5 - (1 - swap) * 1.1), low))
        return page.image

    card = _fruit_card(sheet, words)
    seconds = 1.7 + 0.42 * count
    return play([(seconds, advert), (3.6, question)], [head, ask, card], open_circle)


# The calendar


EVENTS = [
    ("#feaccf", "#41001b"),
    ("#e5ffa6", "#043020"),
    ("#b9d9cd", "#043020"),
    ("#e7fe65", "#043020"),
]


def _event(page: Page, sheet: Sheet, text: str, box: tuple, number: int) -> None:
    color, ink = EVENTS[number % len(EVENTS)]
    x, y, w, h = box
    u = sheet.unit
    page.shape("rounded", box, color, 12 * u)
    page.shape("rounded", (x, y, 12 * u, h), ink, 4 * u)
    page.text(
        text,
        (x + 34 * u, y, w - 50 * u, h),
        round(min(46 * u, h * 0.6)),
        ink,
        on=color,
        weight=700,
        valign="middle",
        most_lines=1,
        in_picture=True,
    )


def _hours(page: Page, sheet: Sheet, box: tuple, first: int = 9, count: int = 8) -> None:
    x, y, w, h = box
    u = sheet.unit
    for number in range(count):
        top = y + h * number / count
        page.shape("rounded", (x, top, w, 3 * u), "#c9d2b8")
        page.text(
            f"{first + number}:00",
            (x, top + 8 * u, 100 * u, 36 * u),
            round(30 * u),
            "#4a5a4f",
            on=page.ground,
            weight=600,
            in_picture=True,
        )


def _day(page: Page, sheet: Sheet, words: dict, box: tuple, share: float) -> tuple:
    """A full day. The break in the middle takes the given share and is returned."""
    x, y, w, h = box
    u, names = sheet.unit, words["meetings"]
    left, wide = x + 116 * u, w - 116 * u
    half, gap = math.ceil(len(names) / 2), 8 * u
    row = (h * (1 - share)) / len(names)
    top = y
    pause = (left, 0.0, wide, 0.0)
    for number, name in enumerate(names):
        if number == half:
            pause = (left, top, wide, h * share - gap)
            top += h * share
        shift = (0, 0.12, 0.05)[number % 3] * wide
        _event(page, sheet, name, (left + shift, top, wide - shift, row - gap), number)
        top += row
    return pause


def _pause(page: Page, sheet: Sheet, text: str, box: tuple) -> None:
    x, y, w, h = box
    page.shape("rounded", box, "#043020", min(14 * sheet.unit, h / 2))
    if h > 40 * sheet.unit:
        page.text(
            text,
            (x + 34 * sheet.unit, y, w - 60 * sheet.unit, h),
            round(min(h * 0.62, 60 * sheet.unit)),
            "#e5ffa6",
            on="#043020",
            weight=800,
            valign="middle",
            most_lines=1,
            in_picture=True,
        )


def _set_card(sheet: Sheet, words: dict) -> Page:
    """Three bowls next to each other, like entries in a row."""
    page, width = end_card(sheet, words, None), sheet.size[0]
    top, room = free_room(page, sheet)
    size = min(room * 0.95, width * 0.31)
    for number in range(3):
        spot = (width * (0.18 + 0.32 * number), top + room / 2)
        page.place(bowl(round(size), number), spot)
    return page


def calendar_static(sheet: Sheet, words: dict) -> Page:
    """The whole ad is a calendar, and the refused break is its headline."""
    page, u = sheet.page(), sheet.unit
    x, y, w, h = sheet.area
    foot = footer(page, sheet, words)
    line = f"{words['answer']} {words['persona']}"
    low = foot - 116 * u
    small(page, sheet, line, (x, low, w, 90 * u), 36)
    day = (x, y, w, low - 24 * u - y)
    _hours(page, sheet, day)
    names, left = words["meetings"], x + 116 * u
    wide, row = w - 116 * u, day[3] * 0.125
    for number in range(4):
        top = day[1] + row * number + (day[3] - 4 * row if number > 1 else 0)
        shift = (0, 0.14, 0.07, 0)[number] * wide
        spot = (left + shift, top + 4 * u, wide - shift, row - 8 * u)
        _event(page, sheet, names[number], spot, number)
    card = (left - 24 * u, day[1] + 2 * row, wide + 24 * u, day[3] - 4 * row)
    page.shape("rounded", card, "#043020", 24 * u)
    inner = (card[0] + 44 * u, card[1] + 36 * u, card[2] - 88 * u, card[3] - 72 * u)
    more = {"color": "#e5ffa6", "on": "#043020", "valign": "middle"}
    headline(page, sheet, words["hook"], inner, 128, **more)
    return page


def calendar_carousel(sheet: Sheet, words: dict) -> list[Page]:
    u, height = sheet.unit, sheet.size[1]
    x, y, w, h = sheet.area
    first = Page(sheet.size, "#043020")
    headline(first, sheet, words["hook"], (x, y, w, h * 0.72), 138, color="#e5ffa6")
    for number in range(2):
        box = (x + w * 0.52 * number, height * 0.84, w * 0.48, 90 * u)
        _event(first, sheet, words["replies"][number], box, number)
    second = sheet.page()
    _hours(second, sheet, (x, y, w, h))
    _pause(second, sheet, words["lunch"], _day(second, sheet, words, (x, y, w, h), 0.075))
    third = Page(sheet.size, "#feaccf")
    headline(third, sheet, words["gap"], (x, y, w, h * 0.6), 150, on="#feaccf")
    third.shape("rounded", (x, height * 0.76, w, 30 * u), "#043020", 15 * u)
    small(third, sheet, words["lunch"], (x, height * 0.81, w, 70 * u), 56, on="#feaccf")
    fourth = sheet.page()
    end = headline(fourth, sheet, words["answer"], (x, y, w, h * 0.27), 80)
    space = (x, end + 34 * u, w, y + h - end - 34 * u)
    _open_day(fourth, sheet, words, space, 0.4)
    return [first, second, third, fourth, _set_card(sheet, words)]


def _open_day(page: Page, sheet: Sheet, words: dict, box: tuple, share: float) -> None:
    """The same day with room for lunch: bowls lie in the break."""
    left, top, wide, tall = _day(page, sheet, words, box, share)
    page.shape("rounded", (left, top, wide, tall), "#043020", 18 * sheet.unit)
    size = min(tall * 0.86, wide / 3.2)
    if size > 40:
        for number in range(3):
            spot = (left + wide * (number + 0.5) / 3, top + tall / 2)
            page.place(bowl(300, number).resize((round(size),) * 2), spot)


def calendar_film(sheet: Sheet, words: dict) -> Film:
    """Meetings grow and press the break flat. Then the break pushes back."""
    u, (_, height) = sheet.unit, sheet.size
    x, y, w, h = sheet.area
    head = sheet.page()
    end = headline(head, sheet, words["hook"], (x, y, w, h * 0.36), 118)
    box = (x, end + 50 * u, w, height * 0.95 - end - 50 * u)
    blank = head.image.copy()
    _hours(head, sheet, box)
    _pause(head, sheet, words["lunch"], _day(head, sheet, words, box, 0.05))

    def squeeze(now: float) -> Image.Image:
        page = sheet.page()
        page.image = blank.copy()
        _hours(page, sheet, box)
        share = 0.42 - 0.37 * ease((now - 0.7) / 2.4)
        _pause(page, sheet, words["lunch"], _day(page, sheet, words, box, share))
        return page.image

    free = sheet.page()
    end = headline(free, sheet, words["answer"], (x, y, w, h * 0.36), 100)
    plain = free.image.copy()
    room = (x, end + 50 * u, w, height * 0.95 - end - 50 * u)
    _open_day(free, sheet, words, room, 0.5)

    def widen(now: float) -> Image.Image:
        page = sheet.page()
        page.image = plain.copy()
        _open_day(page, sheet, words, room, 0.05 + 0.45 * ease((now - 0.5) / 0.9))
        return page.image

    card = _set_card(sheet, words)
    return play([(4.3, squeeze), (3.4, widen)], [head, free, card], slide_up)


OFFICE = {
    "queue": {"static": queue_static, "carousel": queue_carousel, "video": queue_film},
    "boxes": {"static": boxes_static, "carousel": boxes_carousel, "video": boxes_film},
    "fruit": {"static": fruit_static, "carousel": fruit_carousel, "video": fruit_film},
    "calendar": {"static": calendar_static, "carousel": calendar_carousel, "video": calendar_film},
}
