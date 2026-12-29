"""The creative engine: which briefs are refused, what is rendered, and what the index promises."""

import copy
import csv
import json
import re
import shutil
from pathlib import Path

import imageio_ffmpeg
import pytest
from django.conf import settings as project
from django.core.management import CommandError
from django.test import override_settings
from PIL import Image

from engines.creative_engine import copywriter, draw, export, quality
from engines.creative_engine.renderers import video
from engines.creative_engine.templates import shared as layouts
from inbound.models import Lead

BRIEFS = project.BASE_DIR / "creative" / "briefs"
CAMPAIGN = json.loads((project.CAMPAIGNS_DIR / "campaign.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def batch():
    return copy.deepcopy(json.loads((BRIEFS / "pilot.json").read_text(encoding="utf-8")))


@pytest.fixture
def make(tmp_path):
    def run(data, output="out", campaign=CAMPAIGN, companies=frozenset()):
        path = tmp_path / "brief.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return export.make_batch(path, output, campaign, set(companies))

    return run


def only(batch, story=0, form="static"):
    """One story with one format, to keep the tests fast."""
    story = batch["stories"][story]
    story["creatives"] = [c for c in story["creatives"] if c["format"] == form]
    return story


@pytest.fixture(scope="module")
def pilot(tmp_path_factory):
    """The six pilot ads, rendered once for all tests that only look at them."""
    folder = tmp_path_factory.mktemp("pilot")
    with override_settings(VAR_DIR=folder):
        return export.make_batch(BRIEFS / "pilot.json", "pilot", CAMPAIGN, set())


def test_the_pilot_has_two_stories_in_three_formats(pilot):
    assert [ad["reasons"] for ad in pilot.entries] == [[]] * 6
    assert sorted({(ad["story"], ad["format"]) for ad in pilot.entries}) == sorted(
        (story, form) for story in ("bestellzettel", "bauplan") for form in copywriter.FORMATS
    )
    assert {ad["platform"] for ad in pilot.entries} == {"meta", "linkedin"}


def test_every_file_opens_with_the_right_size(pilot):
    wanted = {
        "NUE-01-STATIC": (1080, 1350),
        "NUE-01-CAROUSEL": (1080, 1080),
        "NUE-02-STATIC": (1200, 1200),
        "NUE-02-CAROUSEL": (1080, 1080),
    }
    for ad in pilot.entries:
        if ad["format"] == "video":
            continue
        for name in ad["files"]:
            with Image.open(pilot.folder / name) as picture:
                assert picture.size == wanted[ad["creative_id"]]
    slides = next(ad["files"] for ad in pilot.entries if ad["creative_id"] == "NUE-02-CAROUSEL")
    assert [Path(name).name for name in slides] == [f"slide-{n}.png" for n in range(1, 6)]


def test_the_videos_play_to_the_end(pilot):
    films = {ad["creative_id"]: ad["files"] for ad in pilot.entries if ad["format"] == "video"}
    for key, size in (("NUE-01-VIDEO", (1080, 1920)), ("NUE-02-VIDEO", (1080, 1350))):
        frames = imageio_ffmpeg.read_frames(str(pilot.folder / films[key][0]))
        info = next(frames)
        assert (info["source_size"], info["codec"], info["fps"]) == (size, "h264", 25)
        assert 6 <= sum(1 for _ in frames) / 25 <= 15


def test_the_index_links_every_ad_and_can_be_moved(pilot, tmp_path):
    moved = tmp_path / "moved"
    shutil.copytree(pilot.folder, moved)
    page = (moved / "index.html").read_text(encoding="utf-8")
    links = set(re.findall(r'(?:href|src)="([^"]+)"', page))
    assert all((moved / link).is_file() for link in links)
    assert {name for ad in pilot.entries for name in ad["files"]} <= links
    data = json.loads((moved / "index.json").read_text(encoding="utf-8"))
    for ad in data["creatives"]:
        assert f'id="{ad["creative_id"]}"' in page
        assert ad["hook"] in page
        assert "human review open" in ad["status"]
    assert "/Users/" not in page + json.dumps(data)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Die Musterwerk GmbH isst jetzt anders.", "customer"),
        ("Unsere Kunden essen besser.", "customer"),
        ("Beispielfirma isst jetzt anders.", "customer"),
        ("„Endlich gutes Essen im Büro“", "review"),
        ("Endlich gutes Essen - Erika Musterfrau", "review"),
        ("Fünf Sterne fürs Mittagessen", "review"),
        ("Mittagessen für 5,90 €", "wrong price"),
        ("Mittagessen für fünf Euro", "wrong price"),
        ("Nur 6 pro Gericht", "wrong price"),
        ("Mittagessen ab 6,50", "wrong price"),
        ("Die erste Woche gratis", "unsupported offer"),
        ("Jetzt mit Rabatt", "unsupported offer"),
        ("20 % mehr Leute im Büro", "unsupported number"),
        ("Das beste Mittagessen der Stadt", "unsupported claim"),
        ("Gesundes Essen fürs Team", "health"),
        ("Wir liefern in Nürnberg.", "not confirmed"),
        ("Siemens isst schon mit.", "customer"),
        ("Schon 500 Büros essen mit.", "customer"),
        ("Halb Nürnberg setzt auf uns.", "customer"),
        ("Klimaneutral gekocht.", "environmental"),
        ("Alles bio und regional.", "environmental"),
        ("In 30 Minuten auf dem Tisch.", "service"),
        ("Jederzeit kündbar.", "service"),
        ("Macht Teams produktiver.", "effect"),
        ("Hunderte Gerichte zur Wahl.", "unsupported number"),
        ("Mittagessen {rabattcode}", "placeholder"),
        ("Mittagessen 🍲", "characters"),
        (" ".join(["Mittagspausenverpflegung"] * 9), "does not fit"),
        ("Donaudampfschifffahrtsgesellschaftskapitänsmittagspause", "does not fit"),
    ],
)
def test_wrong_claims_and_overflow_are_rejected(make, batch, text, reason):
    only(batch)["hook"] = text
    batch["stories"] = batch["stories"][:1]
    result = make(batch, companies={"Beispielfirma"})
    [ad] = result.entries
    assert not ad["approved"]
    assert any(reason in found for found in ad["reasons"]), ad["reasons"]
    assert not list((result.folder / "approved").rglob("*.*"))


@pytest.mark.parametrize("place", ["note", "question", "cta", "angle"])
def test_every_free_text_is_checked(make, batch, place):
    story = only(batch)
    batch["stories"] = [story]
    if place == "note":
        story["scene"]["notes"][7] = "Heute gratis"
    elif place == "question":
        story["scene"]["question"] = "Heute gratis?"
    else:
        story[place] = "Heute gratis"
    assert not make(batch).entries[0]["approved"]


def test_a_rejected_ad_leaves_the_approved_folder(make, batch):
    """An earlier approved version must not stay behind either."""
    story = only(batch)
    other = only(batch, 1)
    first = make(batch)
    assert len(list((first.folder / "approved").iterdir())) == 2
    story["hook"] = " ".join(["Mittagspausenverpflegung"] * 9)
    second = make(batch)
    approved = [path.name for path in (second.folder / "approved").iterdir()]
    assert approved == [other["creatives"][0]["creative_id"]]
    assert [p.name for p in (second.folder / "rejected").iterdir()] == ["NUE-01-STATIC"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda b: "{not json", "readable JSON"),
        (lambda b: "[]", "object"),
        (lambda b: {**b, "stories": []}, "missing"),
        (lambda b: b["stories"][0].pop("hook") and b, "missing hook"),
        (lambda b: b["stories"][0].update(hook=7) or b, "hook must be a text"),
        (lambda b: b["stories"][0].update(customer="X") or b, "unknown customer"),
        (lambda b: b["stories"][0].update(layout="collage") or b, "unknown layout"),
        (lambda b: b["stories"][0].update(theme="neon") or b, "unknown theme"),
        (lambda b: b["stories"][0]["scene"].update(notes=["a"]) or b, "notes needs"),
        (lambda b: b["stories"][0]["creatives"][0].update(format="banner") or b, "unknown format"),
        (lambda b: b["stories"][0]["creatives"][0].update(platform="x") or b, "unknown platform"),
        (lambda b: b["stories"][0]["creatives"][0].update(platform=["x"]) or b, "unknown platform"),
        (lambda b: b["stories"][0]["creatives"][0].update(creative_id="../x") or b, "invalid"),
        (lambda b: b["stories"][0]["creatives"][0].update(creative_id=5) or b, "invalid"),
        (
            lambda b: b["stories"][0]["creatives"][0].update(creative_id="nue-02-static") or b,
            "Duplicate",
        ),
    ],
)
def test_a_malformed_brief_renders_nothing(make, batch, tmp_path, change, message):
    with pytest.raises(copywriter.BriefProblem, match=message):
        make(change(batch))
    assert not (tmp_path / "creatives").exists()


@pytest.mark.parametrize("output", ["", ".", "..", "../x", "a/b", "/x/y", ".hidden"])
def test_unsafe_output_names_are_refused(make, batch, output):
    with pytest.raises(copywriter.BriefProblem, match="simple folder name"):
        make(batch, output)


def test_other_peoples_files_are_never_replaced(make, batch, tmp_path):
    folder = tmp_path / "creatives" / "mine"
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("keep")
    with pytest.raises(copywriter.BriefProblem, match="other files"):
        make(batch, "mine")
    (folder.parent / "link").symlink_to(tmp_path)
    with pytest.raises(copywriter.BriefProblem, match="simple folder name"):
        make(batch, "link")
    assert (folder / "notes.txt").read_text() == "keep"


@pytest.mark.parametrize("kind", ["file", "folder", "link", "extra_key", "foreign_path"])
def test_anything_unknown_inside_a_batch_stops_the_rerun(make, batch, tmp_path, kind):
    only(batch)
    only(batch, 1)
    folder = make(batch).folder
    ad, index = folder / "approved" / "NUE-01-STATIC", folder / "index.json"
    data = json.loads(index.read_text(encoding="utf-8"))
    if kind == "file":
        (ad / "review.txt").write_text("keep")
    elif kind == "folder":
        (folder / "approved" / "my-notes").mkdir()
    elif kind == "link":
        (ad / "static.png").unlink()
        (ad / "static.png").symlink_to(tmp_path / "brief.json")
    elif kind == "extra_key":
        index.write_text(json.dumps({**data, "my_review": "keep"}))
    else:
        data["creatives"][0].update(files=["../../x.png"], digests={"../../x.png": ""})
        index.write_text(json.dumps(data))
    before = sorted(folder.rglob("*"))
    with pytest.raises(copywriter.BriefProblem, match="other files"):
        make(batch)
    assert sorted(folder.rglob("*")) == before
    assert [path.name for path in folder.parent.iterdir()] == ["out"]


def test_a_file_added_while_rendering_is_kept(make, batch, monkeypatch):
    only(batch)
    only(batch, 1)
    folder = make(batch).folder
    write = export._write_index

    def add_a_note(*args):
        (folder / "approved" / "note.txt").write_text("keep")
        write(*args)

    monkeypatch.setattr(export, "_write_index", add_a_note)
    with pytest.raises(copywriter.BriefProblem, match="other files"):
        make(batch)
    assert (folder / "approved" / "note.txt").read_text() == "keep"
    assert [path.name for path in folder.parent.iterdir()] == ["out"]


def test_a_failed_recovery_reports_where_the_last_batch_is(make, batch, monkeypatch):
    only(batch)
    only(batch, 1)
    folder = make(batch).folder
    before = (folder / "index.json").read_bytes()
    rename = Path.rename

    def fail(path, target):
        if target == folder:
            raise OSError("disk problem")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(copywriter.BriefProblem, match="last batch is kept in") as problem:
        make(batch)
    kept = Path(str(problem.value).split(" kept in ")[1])
    assert (kept / "index.json").read_bytes() == before
    assert (kept / "approved" / "NUE-01-STATIC" / "static.png").is_file()


def test_missing_files_of_a_batch_are_made_again(make, batch):
    only(batch)
    only(batch, 1)
    first = make(batch)
    (first.folder / first.entries[0]["files"][0]).unlink()
    (first.folder / "index.html").unlink()
    (first.folder / ".DS_Store").write_bytes(b"")
    second = make(batch)
    assert [ad["reused"] for ad in second.entries] == [False, True]
    assert (second.folder / "index.html").is_file()


def test_a_repeated_run_changes_nothing_and_repairs_damage(make, batch):
    only(batch)
    only(batch, 1)
    first = make(batch)
    second = make(batch)
    assert [ad["reused"] for ad in second.entries] == [True, True]
    assert [ad["digests"] for ad in second.entries] == [ad["digests"] for ad in first.entries]
    damaged = second.folder / second.entries[0]["files"][0]
    damaged.write_bytes(b"broken")
    third = make(batch)
    assert [ad["reused"] for ad in third.entries] == [False, True]
    assert third.entries[0]["digests"] == first.entries[0]["digests"]


def test_a_crash_keeps_the_last_good_folder(make, batch, monkeypatch):
    only(batch)
    only(batch, 1)
    before = make(batch)
    batch["stories"][0]["hook"] = "Ein anderer Aufhänger."
    monkeypatch.setattr(export, "_contact_sheet", lambda *args: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        make(batch)
    assert (before.folder / before.entries[0]["files"][0]).is_file()
    assert [path.name for path in before.folder.parent.iterdir()] == ["out"]


@pytest.mark.parametrize("form", ["static", "carousel"])
@pytest.mark.parametrize("change", [{"persona": "HR"}, {"hook": "Heute mal ohne Zettel."}])
def test_a_changed_brief_gives_a_new_ad_without_code_changes(make, batch, form, change):
    story = only(batch, form=form)
    batch["stories"] = [story]
    first = make(batch).entries[0]
    story.update(change)
    second = make(batch).entries[0]
    assert second["approved"]
    assert second["creative_id"] == first["creative_id"]
    assert second["digests"] != first["digests"]


def test_the_price_and_the_call_to_action_come_from_the_campaign(make, batch, monkeypatch):
    campaign = copy.deepcopy(CAMPAIGN)
    campaign["offer"].update(min_cents=805, max_cents=1200, cta="Angebot ansehen")
    story = only(batch, form="carousel")
    batch["stories"] = [story]
    seen = []
    plain = draw.Page.text
    monkeypatch.setattr(
        draw.Page,
        "text",
        lambda self, text, *a, **k: seen.append(text) or plain(self, text, *a, **k),
    )
    assert make(batch, campaign=campaign).entries[0]["approved"]
    assert {"8,05 bis 12,00 €", "Angebot ansehen"} <= set(seen)


def test_a_missing_font_is_reported(make, batch, monkeypatch, tmp_path):
    only(batch)
    batch["stories"] = batch["stories"][:1]
    monkeypatch.setattr(draw, "ASSETS", tmp_path)
    draw.font.cache_clear()
    try:
        [ad] = make(batch).entries
    finally:
        draw.font.cache_clear()
    assert ad["reasons"] == ["missing asset Caveat.ttf"]


def test_damaged_and_wrong_files_are_found(pilot, tmp_path):
    names = {ad["creative_id"]: ad["files"][0] for ad in pilot.entries}
    formats = copywriter.load_settings("formats")["video"]
    film = (pilot.folder / names["NUE-01-VIDEO"]).read_bytes()
    size, seconds = (1080, 1920), 10.0
    good = pilot.folder / names["NUE-01-VIDEO"]
    assert quality.check_film(good, size, seconds, formats) == []
    broken = tmp_path / "video.mp4"
    for data, reason in (
        (b"no film", "not a playable"),
        (film[: len(film) // 2], "readable frames"),
    ):
        broken.write_bytes(data)
        assert reason in " ".join(quality.check_film(broken, size, seconds, formats))
    assert quality.check_film(good, (1080, 1080), seconds, formats)
    picture = tmp_path / "static.png"
    picture.write_bytes((pilot.folder / names["NUE-01-STATIC"]).read_bytes()[:5000])
    assert "not a readable" in quality.check_picture(picture, (1080, 1350))[0]
    Image.new("RGB", (1080, 1350), "#ffffff").save(picture)
    assert "is empty" in quality.check_picture(picture, (1080, 1350))[0]
    assert "expected" in quality.check_picture(picture, (1080, 1080))[-1]


def test_a_film_without_movement_is_found(tmp_path):
    page = draw.Page((320, 320), "#043020")
    page.shape("ellipse", (40, 40, 200, 200), "#ffffff")
    film = layouts.Film(7, lambda now: page.image, [page])
    [path] = video.save(film, tmp_path, (320, 320), 25)
    found = quality.check_film(path, (320, 320), 7, copywriter.load_settings("formats")["video"])
    assert found == ["video.mp4 hardly moves"]


def test_covered_overlapping_and_faint_text_is_found():
    page = draw.Page((1080, 1080), "#ffffff")
    page.text("Mittagessen", (100, 100, 800, 100), 80, "#141414")
    assert quality.check_page(page, (0, 0, 0, 0)) == []
    page.text("Darüber", (120, 110, 800, 100), 80, "#eeeeee")
    picture, words = draw.note("Zettel", 300, "#e7fe65", "#1b2f6b", 5)
    page.stick(picture, (300, 140), words)
    found = " ".join(quality.check_page(page, (0, 0, 0, 0)))
    for problem in (
        "texts overlap",
        "too little contrast: Darüber",
        "text is covered: Mittagessen",
    ):
        assert problem in found
    page = draw.Page((1080, 1080), "#ffffff")
    page.text("Am Rand", (0, 0, 800, 100), 80, "#141414")
    assert "safe area" in quality.check_page(page, (0.06, 0.06, 0.06, 0.06))[0]


def test_ten_different_stories_are_planned_and_pass_the_copy_rules():
    plan = json.loads((BRIEFS / "story_plan.json").read_text(encoding="utf-8"))["stories"]
    pilot_path = BRIEFS / "pilot.json"
    _, creatives = copywriter.read_batch(pilot_path, CAMPAIGN["offer"]["cta"])
    for name in ("story", "angle", "hook", "situation"):
        assert len({story[name] for story in plan}) == 10
    for story in plan:
        texts = {name: story[name] for name in ("story", "persona", "angle", "hook")}
        ad = copywriter.Creative(**{**vars(creatives[0]), **texts})
        assert copywriter.check_copy(ad, CAMPAIGN, set()) == []
    assert {(c.story, c.hook) for c in creatives} == {
        (s["story"], s["hook"]) for s in plan if s["status"] == "pilot"
    }


def test_the_command_reports_and_fails_when_something_is_rejected(campaign, run_command, tmp_path):
    data = json.loads((BRIEFS / "pilot.json").read_text(encoding="utf-8"))
    path = tmp_path / "one.json"
    story = only(data)
    path.write_text(json.dumps(story), encoding="utf-8")  # One story without a batch.
    assert "1 of 1 ads" in run_command("make_creatives", str(path), output="one")
    story["hook"] = "Heute gratis"
    path.write_text(json.dumps(story), encoding="utf-8")
    with pytest.raises(CommandError, match="1 ads were rejected"):
        run_command("make_creatives", str(path), output="one")
    with pytest.raises(CommandError, match="simple folder name"):
        run_command("make_creatives", str(path), output="../one")


@pytest.mark.django_db
@pytest.mark.urls("inbound.urls")
def test_the_creative_id_reaches_the_form_and_the_test_lead(client, pilot):
    key = pilot.entries[2]["creative_id"]
    page = client.get("/" + pilot.entries[2]["form_link"])
    form = page.context["form"]
    assert form.initial["creative_id"] == key
    details = {"name": "Test", "company": "Test", "email": "t@example.com", "headcount": 80}
    client.post("/", {**form.initial, **details})
    assert Lead.objects.get().creative_id == key


# The batch of thirty ads


LAUNCH = BRIEFS / "launch.json"


@pytest.fixture
def launch():
    return json.loads(LAUNCH.read_text(encoding="utf-8"))


def stories_with(batch, *names, form="static"):
    batch["stories"] = [story for story in batch["stories"] if story["story"] in names]
    for number in range(len(batch["stories"])):
        only(batch, number, form)
    return batch


def test_the_launch_brief_has_ten_stories_in_all_formats_on_both_platforms(launch):
    _, creatives = copywriter.read_batch(LAUNCH, CAMPAIGN["offer"]["cta"])
    assert len({ad.creative_id for ad in creatives}) == 30
    for form in copywriter.FORMATS:
        same = [ad for ad in creatives if ad.format == form]
        assert len({ad.story for ad in same}) == 10
        assert sorted(ad.platform for ad in same) == ["linkedin"] * 5 + ["meta"] * 5
    assert len({story["layout"] for story in launch["stories"]}) == 10
    assert {ad.persona for ad in creatives} == {"Office Manager", "HR", "CFO"}
    assert copywriter.find_duplicates(creatives) == {}
    plan = json.loads((BRIEFS / "story_plan.json").read_text(encoding="utf-8"))["stories"]
    assert {(s["story"], s["hook"], s["persona"]) for s in plan} == {
        (s["story"], s["hook"], s["persona"]) for s in launch["stories"]
    }


def test_every_german_launch_ad_has_an_english_twin(launch):
    english = json.loads((BRIEFS / "launch.en.json").read_text(encoding="utf-8"))
    _, creatives = copywriter.read_batch(BRIEFS / "launch.en.json", CAMPAIGN["offer"]["cta"])
    assert {story["language"] for story in english["stories"]} == {"en"}
    assert copywriter.find_duplicates(creatives) == {}
    kinds = {}
    for batch, ending in ((launch, "-EN"), (english, "")):
        kinds[ending] = {
            (ad["creative_id"] + ending, ad["format"], ad["platform"], s["story"], s["persona"])
            for s in batch["stories"]
            for ad in s["creatives"]
        }
    assert kinds["-EN"] == kinds[""] and len(kinds[""]) == 30


@pytest.mark.parametrize("platform", ["meta", "linkedin"])
@pytest.mark.parametrize(
    "name", [story["layout"] for story in json.loads(LAUNCH.read_text())["stories"]]
)
def test_every_layout_is_readable_on_both_platforms(name, platform):
    """Pictures and the resting moments of the films, so an ad can move to the other platform."""
    _, creatives = copywriter.read_batch(LAUNCH, CAMPAIGN["offer"]["cta"])
    formats, brand = copywriter.load_settings("formats"), copywriter.load_settings("brand")
    for ad in (ad for ad in creatives if ad.layout == name):
        assert copywriter.check_copy(ad, CAMPAIGN, set()) + copywriter.check_spelling(ad) == []
        wanted = formats["platforms"][platform][ad.format]
        sheet = layouts.Sheet(
            tuple(wanted["size"]), tuple(wanted["safe"]), brand["themes"][ad.theme]
        )
        words = copywriter.prepare(ad, CAMPAIGN)
        drawn = export.LAYOUTS[name][ad.format](sheet, words)
        pages = [drawn] if isinstance(drawn, draw.Page) else getattr(drawn, "stills", drawn)
        assert [p for page in pages for p in quality.check_page(page, sheet.safe)] == []
        assert quality.check_message(pages, words) == []
        assert {page.size for page in pages} == {sheet.size}
        if ad.format != "static":
            assert "7,90 bis 10,40 €" in {text.text for text in pages[-1].texts}


@pytest.mark.parametrize("name", ["gewerbegebiet", "quittungen"])
def test_the_new_films_play_to_a_still_end_card(make, launch, name):
    [ad] = make(stories_with(launch, name, form="video")).entries
    assert ad["reasons"] == []
    assert ad["measured"]["frames"] == round(ad["measured"]["seconds"] * 25)


def test_a_batch_carries_everything_a_reviewer_needs(make, launch):
    result = make(stories_with(launch, "umzug", "regen", form="carousel"))
    report = json.loads((result.folder / "quality_report.json").read_text(encoding="utf-8"))
    assert report["passed_automatic_checks"] == report["human_review_open"] == 2
    assert report["cost"]["paid_services_eur"] == 0
    assert (result.folder / "brief.json").read_bytes() == (
        result.folder.parents[1] / "brief.json"
    ).read_bytes()
    rows = list(csv.DictReader((result.folder / "index.csv").open(encoding="utf-8")))
    assert [row["creative_id"] for row in rows] == ["NUE-05-CAROUSEL", "NUE-08-CAROUSEL"]
    for row in rows:
        assert all(row.values())
        assert row["human_review"] == "open"
        assert row["tracking_parameter"] == f"creative_id={row['creative_id']}"
        assert all((result.folder / name).is_file() for name in row["files"].split())


def test_a_batch_without_any_approved_ad_still_reports(make, launch):
    batch = stories_with(launch, "regen")
    batch["stories"][0]["hook"] = "Heute gratis"
    result = make(batch)
    report = json.loads((result.folder / "quality_report.json").read_text(encoding="utf-8"))
    assert report["passed_automatic_checks"] == 0
    assert list(report["rejected"]) == ["NUE-08-STATIC"]


def test_a_changed_hook_and_persona_keep_the_earlier_batch(make, launch):
    batch = stories_with(launch, "mikrowelle", "umzug", "regen")
    first = make(batch, "first")
    before = {path: path.read_bytes() for path in first.folder.rglob("*") if path.is_file()}
    batch["stories"][0]["hook"] = "Zwölf Dosen. Eine Mikrowelle."
    batch["stories"][1]["persona"] = "HR"
    path = first.folder.parents[1] / "changed.json"
    path.write_text(json.dumps(batch), encoding="utf-8")
    second = export.make_batch(path, "second", CAMPAIGN, set(), "first")
    assert [ad["approved"] for ad in second.entries] == [True] * 3
    assert [ad["reused"] for ad in second.entries] == [False, False, True]
    same = [
        a["digests"] == b["digests"] for a, b in zip(first.entries, second.entries, strict=True)
    ]
    assert same == [False, False, True]
    assert {p: p.read_bytes() for p in first.folder.rglob("*") if p.is_file()} == before
    with pytest.raises(copywriter.BriefProblem, match="no batch missing"):
        export.make_batch(path, "third", CAMPAIGN, set(), "missing")


def test_the_same_ad_under_another_id_does_not_count(make, launch):
    batch = stories_with(launch, "regen")
    twin = copy.deepcopy(batch["stories"][0])
    twin.update(story="regen_2", angle="Regen", hook=twin["hook"].replace(" ", "  "))
    twin["creatives"][0].update(creative_id="NUE-99", platform="meta")
    batch["stories"].append(twin)
    first, second = make(batch).entries
    assert first["approved"]
    assert second["reasons"] == ["the same ad as NUE-08-STATIC"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"cta": "Lunch-Budget berechnen"}, "does not fit the persona HR"),
        ({"cta": "Jetzt kaufen"}, "not approved"),
        ({"facts": ["plan", "choice", "price"]}, "delivery in Nürnberg is not confirmed"),
        ({"hook": "Wir liefern bei jedem Wetter."}, "delivery in Nürnberg is not confirmed"),
        ({"hook": "Es regnet im im Hof."}, "repeated word"),
        ({"hook": "Es regnet , immer noch."}, "punctuation"),
        ({"hook": "Mittagessen fuer alle."}, "umlauts"),
    ],
)
def test_unfit_calls_to_action_deliveries_and_slips_are_rejected(make, launch, change, reason):
    batch = stories_with(launch, "regen")
    batch["stories"][0].update(change)
    [ad] = make(batch).entries
    assert not ad["approved"]
    assert any(reason in found for found in ad["reasons"]), ad["reasons"]


def test_shapes_over_text_and_real_backgrounds_are_checked():
    page = draw.Page((1080, 1080), "#ffffff")
    page.text("Unter der Schale", (100, 100, 800, 100), 80, "#141414")
    page.place(draw.bowl(300, 1), (300, 150))
    page.shape("rounded", (100, 500, 800, 200), "#141414")
    page.text("Dunkel auf dunkel", (120, 540, 700, 100), 80, "#043020", on="#ffffff")
    found = quality.check_page(page, (0, 0, 0, 0))
    assert "text is covered: Unter der Schale" in found
    assert "too little contrast: Dunkel auf dunkel" in found


def test_an_ad_without_hook_sender_or_call_to_action_is_found():
    words = {"hook": "Aufhänger", "cta": "Weiter", "name": "Absender", "persona": "Botschaft"}
    page = draw.Page((1080, 1080), "#ffffff")
    page.text("Etwas anderes", (100, 100, 800, 100), 80, "#141414")
    found = " ".join(quality.check_message([page], words))
    for missing in ("hook", "call to action", "sender", "persona"):
        assert missing in found


def test_identical_files_stop_the_batch(tmp_path):
    ad = {"approved": True, "format": "static", "files": [], "digests": {"a": "1"}}
    found = quality.check_index(tmp_path, [{**ad, "creative_id": "A"}, {**ad, "creative_id": "B"}])
    assert found == ["B looks exactly like A"]


def test_every_text_without_a_source_is_listed_for_a_person(make, batch):
    """The rules know kinds of mistakes, not the truth. The rest is named, text by text."""
    story = only(batch)
    batch["stories"] = [story]
    story["hook"] = "Mittags kocht der Mond."
    result = make(batch)
    [ad] = result.entries
    assert ad["human_review"] == "open"
    assert ad["texts_to_check"][0] == "Mittags kocht der Mond."
    assert {*story["scene"]["notes"], story["scene"]["question"]} <= set(ad["texts_to_check"])
    # Our own line for the persona is a claim as well, and it has no source.
    assert copywriter.load_settings("brand")["personas"][story["persona"]] in ad["texts_to_check"]
    facts = copywriter.load_settings("facts")["facts"]
    assert not {fact["text"] for fact in facts.values()} & set(ad["texts_to_check"])
    assert CAMPAIGN["offer"]["cta"] not in ad["texts_to_check"]
    page = (result.folder / "index.html").read_text(encoding="utf-8")
    assert "Ohne Quelle, bitte prüfen" in page and page.count("Mittags kocht der Mond.") >= 2
    assert "Mittags kocht der Mond." in (result.folder / "index.csv").read_text(encoding="utf-8")


def test_the_gallery_speaks_the_language_of_its_ads(tmp_path):
    brief = project.TEST_DATA_DIR / "ads.en.json"
    result = export.make_batch(brief, "english", CAMPAIGN, set())
    page = (result.folder / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in page and "A person still has to check" in page
    assert "review by a person open" in page and "No person has approved them yet" in page
    data = json.loads((result.folder / "index.json").read_text(encoding="utf-8"))
    german = copywriter.load_settings("gallery")
    for text in (german["note"], *german["human_review"], german["to_review"], "Aufhänger"):
        assert text not in page and text not in str(data), text
    assert re.search(r"Made in \d+\.\d+ seconds", page)


def test_an_older_german_gallery_of_english_ads_is_corrected_without_touching_the_ads(monkeypatch):
    brief = project.TEST_DATA_DIR / "ads.en.json"
    with monkeypatch.context() as before:
        before.setattr(export, "_language", lambda creatives: "de")
        folder = export.make_batch(brief, "older", CAMPAIGN, set()).folder
    assert '<html lang="de">' in (folder / "index.html").read_text(encoding="utf-8")
    ads = json.loads((folder / "index.json").read_text(encoding="utf-8"))["creatives"]
    kept = {path: path.stat() for path in folder.rglob("*") if path.suffix in (".png", ".mp4")}
    assert export.correct_gallery("older", CAMPAIGN["offer"]["cta"]) is True
    assert '<html lang="en">' in (folder / "index.html").read_text(encoding="utf-8")
    assert json.loads((folder / "index.json").read_text(encoding="utf-8"))["creatives"] == ads
    assert {path: path.stat() for path in kept} == kept
    assert sorted(path.name for path in folder.parent.iterdir()) == ["older"]
    assert export.correct_gallery("older", CAMPAIGN["offer"]["cta"]) is False
    assert export.correct_gallery("never-made", CAMPAIGN["offer"]["cta"]) is False
    (folder / "notes.txt").write_text("somebody's own")
    with pytest.raises(copywriter.BriefProblem):
        export.correct_gallery("older", CAMPAIGN["offer"]["cta"])
