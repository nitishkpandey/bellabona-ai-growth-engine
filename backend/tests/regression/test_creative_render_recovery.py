"""Independent creative pilot checks. Run under backend/tests/regression."""

import contextlib
import json
from pathlib import Path

import pytest

from engines.creative_engine import copywriter, export


@pytest.fixture
def pilot(settings, tmp_path):
    settings.VAR_DIR = tmp_path
    source = settings.BASE_DIR / "creative/briefs/pilot.json"
    story = json.loads(source.read_text())["stories"][0]
    story["creatives"] = story["creatives"][:1]
    campaign = json.loads((settings.CAMPAIGNS_DIR / "campaign.json").read_text())

    def render():
        path = tmp_path / "input.json"
        path.write_text(json.dumps(story))
        return export.make_batch(path, "review", campaign, set())

    return story, render


@pytest.mark.parametrize("location", ["index.json", "approved/review.txt"])
def test_unrelated_files_survive_rerender(pilot, tmp_path, location):
    _, render = pilot
    root = tmp_path / "creatives/review"
    if location.startswith("approved"):
        render()
    else:
        root.mkdir(parents=True)
    file = root / location
    file.write_text('{"my_review": "keep"}')
    with contextlib.suppress(copywriter.BriefProblem):
        render()
    assert file.exists() and "keep" in file.read_text()


def test_failed_final_rename_preserves_previous_batch(pilot, monkeypatch):
    story, render = pilot
    result = render()
    index = result.folder / "index.json"
    before = index.read_bytes()
    story["hook"] = "Wer bestellt heute?"
    original = type(index).rename

    def fail_install(path, target):
        if (
            target == result.folder
            and (path / "index.json").exists()
            and "Wer bestellt heute?" in (path / "index.json").read_text()
        ):
            raise OSError("simulated failure installing new batch")
        return original(path, target)

    monkeypatch.setattr(type(index), "rename", fail_install)
    with pytest.raises((OSError, copywriter.BriefProblem)):
        render()
    assert index.exists() and index.read_bytes() == before


@pytest.mark.parametrize(
    "hook", ["Nur 5 Euro pro Gericht", "Wir liefern in Nürnberg", "Gratis testen"]
)
def test_invalid_revision_removes_stale_approval(pilot, hook):
    story, render = pilot
    assert render().entries[0]["approved"]
    story["hook"] = hook
    result = render()
    assert not result.entries[0]["approved"]
    assert not list((result.folder / "approved").iterdir())


def test_changed_brief_is_selectively_rendered(settings, tmp_path):
    settings.VAR_DIR = tmp_path
    source = settings.BASE_DIR / "creative/briefs/pilot.json"
    campaign = json.loads((settings.CAMPAIGNS_DIR / "campaign.json").read_text())
    first = export.make_batch(source, "fresh", campaign, set())
    data = json.loads(source.read_text())
    data["stories"][0]["hook"] = "Wer bestellt heute?"
    path = tmp_path / "changed.json"
    path.write_text(json.dumps(data))
    second = export.make_batch(path, "fresh", campaign, set())
    assert len(second.entries) == 6
    for old, new in zip(first.entries, second.entries, strict=True):
        changed = old["story"] == data["stories"][0]["story"]
        assert new["approved"] and new["reused"] != changed
        assert (old["digests"] != new["digests"]) == changed


@pytest.mark.parametrize(
    "name",
    [
        "engines/creative_engine/copywriter.py",
        "engines/creative_engine/quality.py",
        "engines/creative_engine/export.py",
        "engines/creative_engine/renderers/static.py",
        "engines/creative_engine/renderers/carousel.py",
        "engines/creative_engine/renderers/video.py",
        "engines/creative_engine/settings/brand.json",
        "engines/creative_engine/settings/facts.json",
        "engines/creative_engine/settings/formats.json",
        "engines/creative_engine/draw.py",
        "engines/creative_engine/templates/shared.py",
        "engines/creative_engine/templates/around.py",
        "engines/creative_engine/templates/office.py",
        "creative/assets/Caveat.ttf",
        "creative/assets/Figtree.ttf",
    ],
)
def test_an_ad_is_rendered_again_after_a_change_of_the_program(settings, pilot, monkeypatch, name):
    _, render = pilot
    render()
    assert render().entries[0]["reused"]
    changed, plain = settings.BASE_DIR / name, Path.read_bytes
    assert changed.is_file()
    monkeypatch.setattr(
        Path, "read_bytes", lambda self: plain(self) + b" " * (self.resolve() == changed)
    )
    assert not render().entries[0]["reused"]
