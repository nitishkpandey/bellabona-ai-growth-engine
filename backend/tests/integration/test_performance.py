"""Ad results: import, arithmetic, recommendations and the next batch. All numbers are invented."""

import csv
import json
from dataclasses import replace
from datetime import date

import pytest
from django.conf import settings as project
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import CommandError

from creative.experiments import results
from creative.models import CreativeRelease, CreativeVersion, PerformanceResult
from crm.models import Company, Contact
from engines.creative_engine import feedback, regeneration
from engines.creative_engine.copywriter import price_words, read_batch
from inbound.models import FollowUpTask, Lead

pytestmark = pytest.mark.django_db
BRIEF = project.BASE_DIR / "creative" / "briefs" / "launch.json"
RULES = feedback.load_settings()


@pytest.fixture(autouse=True)
def private_folder(settings, tmp_path):
    settings.VAR_DIR = tmp_path


@pytest.fixture
def ads(config):
    """All ads of the launch brief, registered without drawing them."""
    _, creatives = read_batch(BRIEF, config["offer"]["cta"])
    for number, ad in enumerate(creatives):
        content = results.visible_content(ad, config)
        CreativeVersion(
            creative_id=ad.creative_id,
            variant_id=f"v{number}",
            **{k: content[k] for k in ("story", "persona", "format", "platform")},
            content=content,
            files={"a.png": str(number)},
        ).save()
    return {version.creative_id: version for version in CreativeVersion.objects.all()}


@pytest.fixture
def write(tmp_path, ads):
    def make(*changes, name="r.csv"):
        path = tmp_path / name
        with path.open("w", newline="", encoding="utf-8") as handle:
            table = csv.DictWriter(handle, results.COLUMNS)
            table.writeheader()
            for change in changes:
                version = ads.get(change.get("creative_id", "NUE-01-STATIC"), ads["NUE-01-STATIC"])
                base = {
                    "creative_id": version.creative_id,
                    "variant_id": version.variant_id,
                    "platform": version.platform,
                    "period_start": "2027-01-04",
                    "period_end": "2027-01-17",
                    "impressions": 20000,
                    "clicks": 200,
                    "spend_eur": "300.00",
                    "leads": 20,
                    "qualified_leads": 10,
                    "source": "sim",
                    "simulated": "yes",
                }
                table.writerow({**base, **change})
        return path

    return make


def ad(key, clicks: int | None = 200, **changes):
    values = {"story": key, "persona": "p", "format": "static", "platform": "meta"}
    values |= {"periods": (("a", "b"),), "impressions": 20000, "spend_cents": 30000}
    values |= {"leads": 20, "qualified_leads": 10, **changes}
    return feedback.Performance(key, f"v-{key}", clicks=clicks, **values)


def judged(*found):
    return {row["ad"].creative_id: row for row in feedback.recommend(list(found), RULES)}


def test_metrics_match_a_calculation_by_hand():
    assert feedback.calculate_metrics(vars(ad("a"))) == {
        "click_through_rate": 0.01,
        "click_to_lead_rate": 0.1,
        "cost_per_click": 1.5,
        "cost_per_lead": 15,
        "cost_per_qualified_lead": 30,
    }


def test_zero_and_missing_values_give_no_rate_instead_of_an_error():
    zero = ad("a", 0, impressions=0, leads=0, qualified_leads=0, spend_cents=0)
    assert set(feedback.calculate_metrics(vars(zero)).values()) == {None}
    assert feedback.calculate_metrics(vars(ad("a", None)))["click_through_rate"] is None
    assert judged(zero, ad("b"))["a"]["recommendation"] == feedback.INSUFFICIENT


def test_the_chance_of_a_difference_matches_a_known_example():
    # 200 and 300 of 20,000: share 0.0125, z = 4.5004, two-sided p = 6.8e-6
    assert feedback.probability_of_chance(200, 20000, 300, 20000) == pytest.approx(6.8e-6, rel=0.01)


def test_clear_differences_and_small_samples():
    found = judged(ad("good", 300, leads=30, qualified_leads=15), ad("bad", 150), ad("mid"))
    assert found["good"]["recommendation"] == feedback.PROMISING
    assert found["bad"]["recommendation"] == feedback.UNDERPERFORMING
    small = judged(ad("good", 45, impressions=3000), ad("mid"))
    assert small["good"]["recommendation"] == feedback.INSUFFICIENT
    assert "3000 impressions" in small["good"]["reason"]


def test_tied_ads_have_no_winner_and_a_stable_order():
    rows = feedback.recommend([ad("b"), ad("a")], RULES)
    assert {row["recommendation"] for row in rows} == {feedback.CONTINUE}
    assert [r["ad"].creative_id for r in regeneration.rank_parents(rows, RULES)] == ["a", "b"]


@pytest.mark.parametrize("field", ["platform", "persona", "format", "periods"])
def test_unlike_ads_are_never_compared(field):
    other = replace(ad("b", 400), **{field: (("c", "d"),) if field == "periods" else "other"})
    assert judged(ad("a"), other)["a"]["comparison"] is None


def test_a_renewed_ad_is_never_compared_with_the_one_showing_the_old_price():
    old, new, again = ad("a"), ad("b", 400, origin="a"), ad("c", 300, origin="a")
    rows = {r["ad"].creative_id: r for r in feedback.recommend([old, new, again], RULES)}
    assert all(row["comparison"] is None for row in rows.values())
    rows = {r["ad"].creative_id: r for r in feedback.recommend([old, new, ad("x")], RULES)}
    assert rows["a"]["comparison"]["against"] == rows["b"]["comparison"]["against"] == ["x"]


def test_a_variant_is_compared_with_its_parent_only():
    found = judged(ad("a"), ad("b", 400), ad("a2", parent="a", changed="hook"))
    assert found["a2"]["comparison"]["against"] == ["a"]
    assert found["a"]["comparison"]["against"] == ["b"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"clicks": -1}, "whole number"),
        ({"spend_eur": "-5"}, "123.45"),
        ({"impressions": ""}, "whole number"),
        ({"clicks": 20001}, "cannot come from"),
        ({"leads": 201}, "cannot come from"),
        ({"qualified_leads": 21}, "cannot come from"),
        ({"clicks": "", "leads": 5}, "cannot come from"),
        ({"creative_id": "UNKNOWN"}, "unknown creative_id"),
        ({"variant_id": "other"}, "variant_id"),
        ({"platform": "linkedin"}, "made for"),
        ({"simulated": ""}, "yes or no"),
        ({"simulated": "no", "period_end": "9999-12-31"}, "future"),
        ({"period_end": "2027-01-01"}, "ends before"),
    ],
)
def test_bad_rows_stop_the_whole_import(write, change, reason):
    path = write({"creative_id": "NUE-02-STATIC"}, change)
    with pytest.raises(results.ResultProblem, match=reason):
        results.import_results(path)
    assert not PerformanceResult.objects.exists()


def test_the_same_import_adds_nothing_and_changed_numbers_need_a_new_source(write):
    assert results.import_results(write({})) == (1, 0)
    assert results.import_results(write({})) == (0, 1)
    changed = write({"clicks": 100})
    with pytest.raises(results.ResultProblem, match="other numbers"):
        results.import_results(changed)
    with pytest.raises(results.ResultProblem, match="other numbers"):
        results.import_results(write({"period_start": "2027-01-10"}))
    assert results.import_results(changed, "second") == (1, 0)
    assert PerformanceResult.objects.get(source="sim").clicks == 200


def test_stored_ads_and_results_cannot_be_changed_or_deleted(write, ads):
    results.import_results(write({}))
    for record in (PerformanceResult.objects.get(), ads["NUE-01-STATIC"]):
        for change in (record.save, record.delete, type(record).objects.all().delete):
            with pytest.raises(ValidationError):
                change()
        with pytest.raises(ValidationError):
            type(record).objects.update(created_at=None)


def test_changed_content_cannot_keep_its_id(campaign, ads, tmp_path, run_command, config):
    data = json.loads(BRIEF.read_text(encoding="utf-8"))
    data["stories"][0]["hook"] = "Wer sammelt heute?"
    path = tmp_path / "changed.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CommandError, match="new creative_id"):
        run_command("make_creatives", str(path), output="changed")
    _, same = read_batch(BRIEF, config["offer"]["cta"])
    assert results.find_changed_ads(same, config) == []


def test_simulated_and_real_results_stay_apart_and_make_no_leads(write, ads):
    results.import_results(write({}))
    real = {"creative_id": "NUE-02-STATIC", "simulated": "no"}
    past = {"period_start": "2026-12-01", "period_end": "2026-12-02"}
    with pytest.raises(results.ResultProblem, match="mix"):
        results.import_results(write({**real, **past}))
    # An ad that no person released cannot have run.
    with pytest.raises(results.ResultProblem, match="never released"):
        results.import_results(write({**real, **past}), "real")
    person = User.objects.create_user("reviewer")
    CreativeRelease(version=ads["NUE-02-STATIC"], released_by=person).save()
    results.import_results(write({**real, **past}), "real")
    assert results.load_performance("sim")[1] is True
    assert results.load_performance("real")[1] is False
    assert not any(m.objects.exists() for m in (Lead, FollowUpTask, Company, Contact))


def plan(write, config, changes, source, use_model=False):
    results.import_results(write(*changes), source)
    found, simulated = results.load_performance(source)
    rows = feedback.recommend(found, RULES)
    return regeneration.plan_next_batch(rows, source, simulated, config, set(), RULES, use_model)


GROUP = ("NUE-06-STATIC", "NUE-08-STATIC", "NUE-10-STATIC")

LEVEL = ("NUE-05-STATIC", "NUE-07-STATIC")  # Another group, where both ads do equally well.


def with_best(best):
    better = {"clicks": 400, "leads": 40, "qualified_leads": 20}
    return [{"creative_id": key, **(better if key == best else {})} for key in (*GROUP, *LEVEL)]


def test_other_results_lead_to_another_batch(write, config):
    first = plan(write, config, with_best(GROUP[0]), "one")
    second = plan(write, config, with_best(GROUP[2]), "two")
    assert first.variants[0]["parent_creative_id"] == GROUP[0]
    assert second.variants[0]["parent_creative_id"] == GROUP[2]
    assert first.brief["stories"] != second.brief["stories"]
    again = plan(write, config, with_best(GROUP[0]), "one")
    assert again == first


def test_each_variant_changes_one_thing_and_gets_its_own_id(write, config, ads, tmp_path):
    made = plan(write, config, with_best(GROUP[0]), "one")
    path = tmp_path / "next.json"
    path.write_text(json.dumps(made.brief), encoding="utf-8")
    _, creatives = read_batch(path, config["offer"]["cta"])
    assert len({c.creative_id for c in creatives} - set(ads)) == 3
    for creative in creatives:
        parent = ads[creative.experiment["parent_creative_id"]]
        changed = results._changed_fields(parent.content, results.visible_content(creative, config))
        assert changed == {creative.experiment["changed_variable"]}
        assert creative.experiment["simulated"] is True


def test_claims_invented_by_the_model_are_refused(write, config, monkeypatch):
    bad = [
        "Nur 5 Euro pro Essen",
        "Das beste Mittagessen",
        "Wir liefern täglich",
        "Schon 300 Teams",
    ]
    monkeypatch.setattr(regeneration, "ask_model", lambda *a: json.dumps({"hooks": bad}))
    made = plan(write, config, with_best(GROUP[0]), "one", use_model=True)
    assert len(made.variants) == 3
    assert not {item["new_value"] for item in made.variants} & set(bad)
    assert {i["origin"] for i in made.variants if i["changed_variable"] == "hook"} == {
        "written alternative"
    }


@pytest.mark.parametrize("answer", ["no json", "[]", '{"hooks": [1]}', '{"hooks": "a"}'])
def test_a_broken_model_answer_falls_back(write, config, monkeypatch, answer):
    monkeypatch.setattr(regeneration, "ask_model", lambda *a: answer)
    made = plan(write, config, with_best(GROUP[0]), "one", use_model=True)
    assert len(made.variants) == 3
    assert any("written alternatives are used" in note for note in made.notes)


def test_the_commands_render_register_and_repeat(campaign, write, run_command, tmp_path, client):
    path = write(*with_best(GROUP[0]))
    run_command("import_performance", str(path), source="one")
    for _ in range(2):
        run_command("plan_next_batch", source="one", no_model=True)
    variants = CreativeVersion.objects.exclude(parent=None)
    assert variants.count() == 3
    folder = tmp_path / "experiments" / "one"
    names = {"performance.csv", "performance_summary.json", "recommendations.csv"}
    assert {p.name for p in folder.iterdir()} == names | {"next_batch.json", "report.html"}
    assert "SIMULATED" in (folder / "report.html").read_text(encoding="utf-8")
    assert not Lead.objects.exists()


def test_the_same_seed_gives_the_same_marked_numbers(ads, run_command, tmp_path):
    dates = {"start": date(2027, 1, 4), "end": date(2027, 1, 17)}
    for name, seed in (("a", 1), ("b", 1), ("c", 2)):
        run_command("simulate_performance", source=name, seed=seed, **dates)
    texts = [(tmp_path / "experiments" / f"{n}.csv").read_text(encoding="utf-8") for n in "abc"]
    assert texts[0].replace(",a,yes", ",b,yes") == texts[1]
    assert texts[2].replace(",c,yes", ",b,yes") != texts[1]
    assert texts[0].count(",a,yes") == len(ads) == 30
    with pytest.raises(CommandError, match="another --source"):
        run_command("simulate_performance", source="a", seed=1, **dates)
    assert results.import_results(tmp_path / "experiments" / "a.csv") == (30, 0)


@pytest.fixture
def rendered(campaign, run_command, tmp_path):
    """Two finished ads in a batch folder that are not registered yet."""
    brief = json.loads(BRIEF.read_text(encoding="utf-8"))
    brief["stories"] = brief["stories"][:2]
    for story in brief["stories"]:
        story["creatives"] = [ad for ad in story["creatives"] if ad["format"] == "static"]
    path = tmp_path / "input.json"
    path.write_text(json.dumps(brief), encoding="utf-8")
    run_command("make_creatives", str(path), output="one")
    return tmp_path / "creatives" / "one"


def edit_json(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def forget_content(folder):
    """Batches from before the content checksum do not have one."""
    edit_json(
        folder / "index.json", lambda d: [ad.pop("content_digest", None) for ad in d["creatives"]]
    )


@pytest.mark.parametrize("old_batch", [False, True])
@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["stories"][1].update(hook="Wer sammelt heute ein?"),
        lambda d: d["stories"][1].update(theme="wine"),
        lambda d: d["stories"][1].update(angle="Eine andere Idee"),
        lambda d: d["stories"][0]["scene"]["notes"].__setitem__(0, "Heute lieber Suppe"),
        lambda d: d["stories"][1]["creatives"][0].update(platform="meta"),
        lambda d: d["stories"][1]["creatives"][0].update(creative_id="RENAMED"),
        lambda d: d["stories"].pop(),
    ],
)
def test_a_brief_edited_after_rendering_registers_nothing(rendered, run_command, old_batch, change):
    if old_batch:
        forget_content(rendered)
    edit_json(rendered / "brief.json", change)
    with pytest.raises(CommandError):
        run_command("register_creatives", "one")
    assert not CreativeVersion.objects.exists()


def test_a_price_changed_after_rendering_registers_nothing(rendered, config):
    config["offer"]["max_cents"] += 100
    with pytest.raises(results.ResultProblem, match="Render the batch again"):
        results.register_batch("one", config)
    assert not CreativeVersion.objects.exists()


def test_an_unchanged_old_batch_registers_once(rendered, run_command):
    forget_content(rendered)
    assert "2 ads registered, 0 already" in run_command("register_creatives", "one")
    assert "0 ads registered, 2 already" in run_command("register_creatives", "one")


def test_no_clicks_are_insufficient_evidence_without_any_minimum():
    rules = {**RULES, "minimum": {}, "primary_metric": "click_to_lead_rate"}
    none = ad("a", 0, leads=0, qualified_leads=0)
    found = {r["ad"].creative_id: r for r in feedback.recommend([none, ad("b"), ad("c")], rules)}
    assert found["a"]["recommendation"] == feedback.INSUFFICIENT
    assert found["b"]["comparison"]["against"] == ["c"]


def test_a_handful_of_events_is_never_significant():
    # The formula alone would give p = 0.046 for 2 of 2 against 0 of 2.
    assert feedback.probability_of_chance(2, 2, 0, 2) == 1
    assert feedback.probability_of_chance(4, 1000, 0, 1000) == 1
    assert feedback.probability_of_chance(0, 0, 5, 10) == 1


def test_a_weak_lead_rate_changes_only_the_call_to_action(campaign, write, ads, run_command):
    weak = {"clicks": 400, "leads": 16, "qualified_leads": 16}
    rows = [{"creative_id": key, **(weak if key == GROUP[2] else {})} for key in GROUP]
    run_command("import_performance", str(write(*rows)), source="cta")
    run_command("plan_next_batch", source="cta", no_model=True)
    [variant] = CreativeVersion.objects.filter(parent=ads[GROUP[2]])
    assert variant.experiment["changed_variable"] == "cta"
    assert variant.experiment["metrics"]["test_metric"] == "click_to_lead_rate"
    assert variant.content["hook"] == ads[GROUP[2]].content["hook"]
    assert results._changed_fields(ads[GROUP[2]].content, variant.content) == {"cta"}


@pytest.mark.urls("inbound.urls")
def test_the_new_id_reaches_the_form(client, ads):
    key = regeneration.variant_name("NUE-06-STATIC", "hook", "Neu")
    assert f'value="{key}"' in client.get("/", {"creative_id": key}).content.decode()


def test_no_model_skips_saved_model_hooks(campaign, write, run_command, monkeypatch, tmp_path):
    hook = "Wer kümmert sich heute um das Mittagessen?"
    monkeypatch.setattr(regeneration, "suggest_hooks", lambda *args: [hook])
    run_command("import_performance", str(write(*with_best(GROUP[0]))), source="mixed")
    run_command("plan_next_batch", source="mixed", output="model")
    saved = CreativeVersion.objects.filter(content__hook=hook)
    assert saved.count() == 3
    monkeypatch.setattr(regeneration, "suggest_hooks", lambda *args: pytest.fail("model called"))
    for _ in range(2):
        run_command("plan_next_batch", source="mixed", output="written", no_model=True)
    brief = json.loads((tmp_path / "experiments/written/next_batch.json").read_text())
    assert len(brief["stories"]) == 3
    assert all(story["hook"] != hook for story in brief["stories"])
    assert saved.count() == 3
    assert CreativeVersion.objects.exclude(parent=None).count() == 6


@pytest.mark.parametrize("source,allowed", [(None, True), ("written", True), ("model", False)])
def test_no_model_checks_inherited_hook(ads, source, allowed):
    original = ads[GROUP[0]]
    hook = regeneration._written_hooks(original.story)[0]
    variant = CreativeVersion(
        parent=original,
        content={"hook": hook},
        story=original.story,
        experiment={"changed_variable": "hook"},
    )
    if source:
        variant.experiment["hook_source"] = source
    button = CreativeVersion(parent=variant, experiment={"changed_variable": "cta"})
    assert regeneration._written_version(button) is allowed
    variant.content["hook"] = "Unbekannte Herkunft"
    assert not regeneration._written_version(button)


@pytest.mark.parametrize(
    "change", [{"cta": "Angebot ansehen"}, {"max_cents": 1190}, {"cta": "Neu", "min_cents": 800}]
)
def test_a_new_price_or_button_renews_the_ad_before_testing_it(
    campaign, write, run_command, tmp_path, ads, change
):
    run_command("import_performance", str(write(*with_best(GROUP[0]))), source="one")
    for name, value in change.items():
        setattr(campaign, f"offer_{name}", value)
    campaign.save()
    for _ in range(2):
        text = run_command("plan_next_batch", source="one", no_model=True)
    assert "renewed, because" in text
    price = price_words(campaign.as_settings()["offer"])
    renewed = CreativeVersion.objects.exclude(pk__in=[ad.pk for ad in ads.values()])
    assert renewed.count() == 3
    kept = "Benefit fürs Team durchrechnen"  # Approved for its persona, whatever the campaign.
    for version in renewed:
        old = version.parent.content
        outdated = "min_cents" in change or "max_cents" in change or old["cta"] != kept
        # The link to the old ad stays, but a changed price is no test of a hook.
        assert (version.experiment["changed_variable"] == "campaign") is outdated
        if outdated:
            assert version.content["hook"] == old["hook"]
            assert version.content["cta"] == (kept if old["cta"] == kept else campaign.offer_cta)
        assert version.content["words"]["price_line"].startswith(price)
    # Once the renewed ads have results, they are tested as usual.
    first = next(v for v in renewed if v.experiment["changed_variable"] == "campaign")
    row = {"creative_id": first.creative_id, "variant_id": first.variant_id,
           "platform": first.platform}  # fmt: skip
    run_command("import_performance", str(write(row)), source="two")
    run_command("plan_next_batch", source="two", no_model=True)
    assert CreativeVersion.objects.filter(parent=first).exists()
    [renewed_ad], _ = results.load_performance("two")
    assert (renewed_ad.parent, renewed_ad.origin) == ("", first.parent.creative_id)
    assert "use the results of its renewal" in run_command(
        "plan_next_batch", source="one", output="three", no_model=True
    )


@pytest.mark.parametrize("hook", [None, "Wer sammelt heute ein?"])
def test_a_renewal_may_change_nothing_but_the_offer(rendered, campaign, run_command, hook):
    run_command("register_creatives", "one")
    campaign.offer_max_cents += 100
    campaign.save()
    brief = json.loads((rendered / "brief.json").read_text(encoding="utf-8"))
    story = brief["stories"][0]
    [item] = story["creatives"]
    item["experiment"] = {
        "parent_creative_id": item["creative_id"],
        "changed_variable": "campaign",
        "reason": "New price",
        "hypothesis": "None",
        "metrics": {},
        "source": "one",
        "simulated": True,
    }
    item["creative_id"] = "RENEWED"
    story["hook"] = hook or story["hook"]
    path = rendered.parents[1] / "two.json"
    path.write_text(json.dumps({"batch": "two", "stories": [story]}), encoding="utf-8")
    run_command("make_creatives", str(path), output="two")
    if hook:
        with pytest.raises(CommandError, match="more or less than one thing"):
            run_command("register_creatives", "two")
    else:
        assert "1 ads registered" in run_command("register_creatives", "two")


def test_a_renewal_says_what_really_changed(write, config, monkeypatch):
    real = regeneration.visible_content

    def reworded(ad, campaign):
        content = real(ad, campaign)
        return {**content, "words": {**content["words"], "persona": "Neue Zeile."}}

    monkeypatch.setattr(regeneration, "visible_content", reworded)
    made = plan(write, config, with_best(GROUP[0]), "one")
    for item in made.variants:
        assert item["new_value"] == "Neue Zeile." != item["old_value"]
        assert "wording" in item["reason"]
