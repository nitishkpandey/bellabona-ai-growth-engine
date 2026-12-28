"""A carousel: one numbered picture for each slide."""

from pathlib import Path

from engines.creative_engine.draw import Page


def save(pages: list[Page], folder: Path) -> list[Path]:
    files = []
    for number, page in enumerate(pages, 1):
        files.append(folder / f"slide-{number}.png")
        page.image.save(files[-1])
    return files
