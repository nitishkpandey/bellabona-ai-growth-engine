"""A static ad: one picture."""

from pathlib import Path

from engines.creative_engine.draw import Page


def save(page: Page, folder: Path) -> list[Path]:
    path = folder / "static.png"
    page.image.save(path)
    return [path]
