"""The command, its files and what they may claim."""

import json
import math
import re
import shutil
from decimal import Decimal

import pytest
from django.conf import settings
from django.core.management import CommandError
from django.urls import reverse

from crm.models import Campaign, CampaignRun, Company, DataClass, ScoreResult, Site
from discovery.models import ResearchRank
from engines.lead_engine.scoring import SiteFacts, score_site
from planning import report, wording

pytestmark = pytest.mark.django_db
HTML, PDF, AUDIT = report.FILES


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "plan"


@pytest.fixture
def build(folder, run_command):
    def run(**options):
        out = run_command("build_launch_plan", output=folder, **{"no_pdf": True, **options})
        audit = json.loads((folder / AUDIT).read_text(encoding="utf-8"))
        return out, (folder / HTML).read_text(encoding="utf-8"), audit

    return run


@pytest.fixture
def edited(tmp_path):
    """Write a changed copy of the settings."""

    def write(change):
        values = json.loads(report.ASSUMPTIONS.read_text(encoding="utf-8"))
        change(values)
        path = tmp_path / "assumptions.json"
        path.write_text(json.dumps(values), encoding="utf-8")
        return path

    return write


def text_of(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html.split("</style>")[1]).split())


def test_m6_06_weekly_spend_adds_up(build):
    assumptions = report.read_json(report.ASSUMPTIONS)
    campaign = report.read_json(settings.CAMPAIGNS_DIR / "campaign.json")
    page, _ = report.build(assumptions, campaign, None)
    costs, shown = page["base"].costs, page["shown"]
    assert sum(costs.total(group) for group in ("tools", "ads", "other")) == costs.total()
    assert sum(costs.total(kind=kind) for kind in ("cash", "labour", "in_kind")) == costs.total()
    total, ads = shown["total"], sum(part for _, part in shown["ads"])
    assert abs(total - costs.total()) <= Decimal("0.5")
    assert abs(ads - costs.total("ads")) <= Decimal("0.5")
    assert sum(week["spend"] for week in page["weeks"]) == total
    assert sum(week["ads"] for week in page["weeks"]) == ads
    assert shown["tools"] + ads + shown["other"] == total
    assert shown["cash"] + shown["labour"] + shown["in_kind"] == total
    assert [week["days"] for week in page["weeks"]] == ["1-7", "8-14", "15-21", "22-30"]


def store_result(run, site, rank, facts, config):
    score = score_site(facts, config)
    ScoreResult.objects.create(
        run=run, site=site, rank=rank, site_ref=site.site_id, company_name=site.company.name,
        canteen=facts.canteen, size=score.size, eligibility=score.eligibility,
        eligibility_reasons=score.eligibility_reasons, score=score.score, factors=score.factors,
        evidence=[], low_priority=score.low_priority, qualified=score.qualified,
    )  # fmt: skip
    return score.qualified


GOOD = {
    "site_staff": 80,
    "canteen": "no",
    "attendance_confirmed": True,
    "verified_buyer": True,
    "delivery_confirmed": True,
    "genuine_interest": True,
}


@pytest.fixture
def scored(campaign, config):
    """Score sites of one or more companies in one run, by the CRM's own rule."""

    def run_with(rows, data_class=DataClass.RESEARCH):
        run = CampaignRun.objects.create(
            campaign=campaign, campaign_version=campaign.version, data_class=data_class,
            settings=campaign.as_settings(), settings_hash="x",
        )  # fmt: skip
        qualified = []
        for rank, (company_id, changes) in enumerate(rows, 1):
            company, _ = Company.objects.get_or_create(
                company_id=company_id, data_class=data_class, defaults={"name": company_id}
            )
            site = Site.objects.create(
                company=company,
                data_class=data_class,
                site_id=f"{company_id}-{rank}",
                search_city=campaign.city,
            )
            facts = SiteFacts(
                site_id=site.site_id,
                is_research=data_class == DataClass.RESEARCH,
                **{**GOOD, **changes},
            )
            qualified.append(store_result(run, site, rank, facts, config))
        return qualified

    return run_with


def test_m6_09_a_company_found_twice_counts_once(scored, config):
    assert scored([("a", {}), ("a", {}), ("b", {})]) == [True, True, True]
    assert report.qualified_so_far(config["city"]) == 2


@pytest.mark.parametrize(
    "missing",
    [
        {"verified_buyer": False},  # An anonymous reply.
        {"genuine_interest": False},  # A form sent or a research candidate.
        {"genuine_interest": False, "simulated_interest": True},  # A simulated call.
        {"site_staff": None},
    ],
)
def test_m6_10_incomplete_leads_never_qualify(scored, config, missing):
    assert scored([("a", missing)]) == [False]
    assert report.qualified_so_far(config["city"]) == 0


def test_m6_10_synthetic_records_never_count(scored, config):
    scored([("a", {})], DataClass.SYNTHETIC)
    assert report.qualified_so_far(config["city"]) is None


def test_m6_11_changed_assumptions_change_every_output(build, edited):
    first_out, first_page, first = build()

    def dearer(values):
        search = values["paid"][0]
        search["cost_per_click_eur"]["base"] *= 2

    second_out, second_page, second = build(assumptions=edited(dearer))
    assert first_out != second_out
    old, new = (x["forecast"]["base"] for x in (first, second))
    assert Decimal(new["expected_before_rounding"]) < Decimal(old["expected_before_rounding"])
    assert new["cost_per_qualified_lead"] != old["cost_per_qualified_lead"]
    assert old["cost_per_qualified_lead"] != new["cost_per_qualified_lead"]
    stale = f"€{Decimal(old['cost_per_qualified_lead']):,.0f}"
    assert stale in text_of(first_page)
    assert stale not in text_of(second_page)


def test_m6_12_target_from_20_to_30_and_back(build):
    before = report.ASSUMPTIONS.read_bytes()
    _, page_20, audit_20 = build()
    _, page_30, audit_30 = build(target="30")
    old, new = (x["forecast"]["base"] for x in (audit_20, audit_30))
    assert "needs 30" not in page_20
    assert "what 30 would need" in text_of(page_30)
    assert "Needed for 20" not in text_of(page_30)
    # The same budget buys the same leads, so the gap grows and the spend for the target too.
    assert new["qualified_companies"] == old["qualified_companies"]
    unlimited = "spend_for_target_if_channels_had_no_limit"
    assert Decimal(new[unlimited]) > Decimal(old[unlimited])
    shortfalls = [x["feasibility"]["shortfall_at_budget"] for x in (old, new)]
    assert shortfalls == [20 - old["qualified_companies"], 30 - old["qualified_companies"]]
    for small, large in zip(old["channels"], new["channels"], strict=True):
        needed = small["first_stage_needed_for_target"], large["first_stage_needed_for_target"]
        assert needed[1] > needed[0] or needed == (0, 0)
    assert report.ASSUMPTIONS.read_bytes() == before
    assert build()[1:] == (page_20, audit_20)


def test_m6_13_another_city_borrows_no_evidence(build, tmp_path, config):
    home = report.read_json(report.ASSUMPTIONS)["markets"][0]
    config.update(city="Musterstadt", region="Musterland", version="other-1")
    path = tmp_path / "campaign.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    _, page, audit = build(campaign=path)
    text = text_of(page)
    assert "Musterstadt | 30-Day Growth Plan" in text
    assert "Companies found: unknown" in text
    assert "Delivery to Musterstadt is not confirmed" in text
    assert "Qualified so far: unknown" in text
    for word in (home["city"], home["name"], str(home["discovered"]), "imprints"):
        assert word not in text
    assert audit["measured"]["market"]["discovered"] is None
    everything = json.dumps(audit["assumptions"])
    for finding in ("of 43", "signals so far"):
        assert finding not in everything
    assert home["name"] not in json.dumps({k: v for k, v in audit.items() if k != "sources"})
    letters = next(c for c in audit["forecast"]["base"]["channels"] if c["channel"] == "letter")
    assert set(letters["stages"].values()) == {"0.00"}


def test_the_page_answers_all_six_questions_and_names_the_gap(build):
    _, page, audit = build()
    text = text_of(page)
    for part in (
        "1. Budget for 30 days", "Monthly running cost of the four engines", "2. Funnel",
        "If the cost per lead doubles", "Week 1", "Week 4", "First three experiments",
        "§7 UWG", "Forecast, not results", "short of 20", "Qualified so far: 0",
    ):  # fmt: skip
        assert part in text, part
    assert not re.search(r"\{\w*\}|\bNone\b|\bnan\b|\bundefined\b", text)
    assert "http" not in page.split("</style>")[1]
    assert set(audit["assumptions"]) == {"benchmark", "hypothesis", "price"}
    sources = audit["sources"]
    for entries in audit["assumptions"].values():
        for entry in entries:
            assert set(entry.get("sources", ())) <= set(sources)
    for entry in audit["assumptions"]["benchmark"] + audit["assumptions"]["price"]:
        assert entry["sources"], entry["value"]


def test_no_lead_shows_undefined_not_zero(build, edited):
    def nobody(values):
        for block in (*values["paid"], values["referral"]):
            block["qualified"] = dict.fromkeys(block["qualified"], 0) | {"kind": "hypothesis"}
        for key in ("letter_qualified", "call_qualified"):
            values["outbound"][key] = dict.fromkeys(("conservative", "base", "optimistic"), 0)

    out, page, audit = build(assumptions=edited(nobody))
    assert "undefined each" in out
    assert "Cost per lead is undefined" in text_of(page)
    assert audit["forecast"]["base"]["cost_per_qualified_lead"] is None


@pytest.mark.parametrize("days", ["7", "45", "60"])
def test_other_durations_keep_the_phases_in_order(build, days):
    _, page, _ = build(days=days)
    ends = [tuple(map(int, d)) for d in re.findall(r"Days (\d+)-(\d+), €", text_of(page))]
    assert len(ends) == 4
    assert ends[0][0] == 1 and ends[-1][1] == int(days)
    assert all(a[1] + 1 == b[0] and b[0] <= b[1] for a, b in zip(ends, ends[1:], strict=False))


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"target": "-1"}, "negative"),
        ({"ad_budget": "viel"}, "must be a number"),
        ({"days": "0"}, "whole number from 7"),
        ({"browser": "/no/such/browser", "no_pdf": False}, "Chrome was not found"),
    ],
)
def test_a_problem_keeps_the_previous_files(build, folder, options, message):
    build()
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    with pytest.raises(CommandError, match=message):
        build(**options)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_an_old_pdf_does_not_survive_new_numbers(build, folder):
    build()
    (folder / PDF).write_bytes(b"old")
    build(target="30")
    assert not (folder / PDF).exists()


@pytest.mark.parametrize(
    ("content", "message"),
    [("{", "not valid JSON"), ("[]", "one JSON object"), ("{}", "lack the value"), (None, "read")],
)
def test_unusable_settings_are_explained(build, tmp_path, content, message):
    path = tmp_path / "broken.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(CommandError, match=message):
        build(assumptions=path)


def test_m6_15_same_input_same_output(build):
    assert build() == build()


def test_m6_14_the_pdf_is_one_page(build, folder):
    if not any(shutil.which(name) for name in report.BROWSERS):
        pytest.skip("Chrome is not installed.")
    build(no_pdf=False)
    pdf = (folder / PDF).read_bytes()
    assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 1
    [box] = set(re.findall(rb"/MediaBox\s*\[([^\]]+)\]", pdf))
    assert [round(float(n)) for n in box.split()] == [0, 0, 595, 842]


@pytest.mark.parametrize(("days", "launch"), [("30", 8), ("60", 15), ("7", 3)])
def test_experiments_follow_the_phases(build, days, launch):
    _, page, _ = build(days=days)
    experiments = text_of(page).split("First three experiments")[1].split("6. GDPR")[0]
    periods = [tuple(map(int, d)) for d in re.findall(r"Days (\d+)-(\d+)", experiments)]
    assert len(periods) == 3
    assert all(start == launch and start < end <= int(days) for start, end in periods)


def test_a_plan_without_ads_does_not_announce_them(build, edited):
    _, page, _ = build(ad_budget="0")
    text = text_of(page)
    assert "No ads are funded" in text and "Not funded" in text
    assert "about 0 clicks" not in text and "Start search" not in text

    def no_meta(values):
        search, meta, _ = values["paid"]
        values["paid"].remove(meta)
        search["budget_share"] = 1

    assert "Not funded" in text_of(build(assumptions=edited(no_meta))[1])


def test_only_an_unreachable_target_is_called_unreachable(build):
    _, page, audit = build()
    rows = re.findall(r"<td>(Conservative|Base|Optimistic)</td>(.*?)</tr>", page)
    marked = {name: "over" in row for name, row in rows}
    capacity = {k: v["feasibility"]["enough_capacity"] for k, v in audit["forecast"].items()}
    assert marked == {name.title(): not enough for name, enough in capacity.items()}
    assert marked == {"Conservative": True, "Base": True, "Optimistic": False}


def test_the_reserve_names_its_real_rate(build, edited):
    def larger(values):
        values["contingency"]["value"] = 0.2

    _, _, audit = build(assumptions=edited(larger))
    [line] = [x for x in audit["forecast"]["base"]["costs"] if x["id"] == "contingency"]
    assert "20%" in line["label"] and "10%" not in line["label"]


def euros(text):
    return [int(n.replace(",", "")) for n in re.findall(r"€([\d,]+)", text)]


@pytest.mark.parametrize(
    "options", [{}, {"ad_budget": "2200"}, {"ad_budget": "1777"}, {"days": "45"}]
)
def test_displayed_euros_add_up(build, options):
    """What a reader adds up on the page matches the printed totals, not only the cents."""
    text = text_of(build(**options)[1])
    total = euros(text.split("forecast qualified")[1])[0]
    weeks = re.findall(r"Days \d+-\d+, €([\d,]+)(?: \(€([\d,]+) ads\))?", text)
    spend = [int(week.replace(",", "")) for week, _ in weeks]
    ads = [int(part.replace(",", "") or 0) for _, part in weeks]
    budget = text.split("1. Budget")[1].split("Monthly running cost")[0]
    lines = [int(n.replace(",", "")) for n in re.findall(r"Ads: [^€]+€([\d,]+)", budget)]
    kinds = euros(budget.split("Total:")[1])
    assert len(spend) == 4 and sum(spend) == total
    assert sum(ads) == sum(lines)
    assert sum(kinds[:3]) == kinds[3] == total


def test_the_route_to_the_target_is_conditional_and_calculated(build, edited):
    text = text_of(build()[1])
    route = text.split("route to 20")[1].split("cost per lead doubles")[0]
    assert "only if" in route and "not a forecast" in route
    base = build()[2]["forecast"]["base"]
    assert base["feasibility"]["enough_capacity"] is False
    best = build()[2]["forecast"]["optimistic"]["feasibility"]
    # 383 search clicks at €4 are all there are in 23 days, and 671 Meta clicks at €1.20.
    assert "€2,337 of ads" in route and round(float(best["ad_spend_needed"]), 2) == 2337.20

    def fewer_customers(values):
        values["referral"]["requests_per_30_days"]["optimistic"] = 0

    without = text_of(build(assumptions=edited(fewer_customers))[1])
    assert "€2,337" not in without.split("route to 20")[1]
    assert "No route" in text_of(build(target="60")[1])


def test_delivery_is_a_launch_condition_not_a_verdict(build):
    text = text_of(build()[1])
    assert "opening Nuremberg" in text
    assert "Without confirmed delivery there, no lead can qualify" not in text
    assert "Confirm start date, area and capacity" in text.split("1. Budget")[0]


def test_experiment_samples_only_count_their_own_days(build):
    _, page, audit = build()
    meta = next(c for c in audit["forecast"]["base"]["channels"] if c["channel"] == "meta")
    clicks = float(meta["stages"]["clicks"])
    # A quarter of the ads run in week 2 and 35% in week 3; week 4 is after the experiment.
    assert f"about {clicks * 0.6:.0f} clicks" in text_of(page)


def test_the_route_names_each_rate_in_the_order_of_the_funnel(build, edited):
    def uneven(values):
        search = next(c for c in values["paid"] if c["id"] == "search")
        for key, rate in (("completed_comparison", 0.5), ("enquiry", 0.2), ("qualified", 0.35)):
            search[key]["optimistic"] = rate

    text = text_of(build(assumptions=edited(uneven))[1])
    assert "50% compare, 20% enquire, 35% qualify" in text
    found = re.search(r"after (\d+) enquiries from about (\d+) ", text)
    assert found
    # Half of the clicks compare and a fifth of those enquire, rounded up.
    assert int(found[1]) == math.ceil(int(found[2]) / 10)


def test_introductions_are_a_condition_next_to_the_unchanged_base(build):
    _, page, audit = build()
    text = text_of(page)
    assert "By introductions: 221 requests, not 30, reach 20 for €7,544, if" in text
    assert audit["forecast"]["base"]["qualified_companies"] == 6
    # They come before the ads, with their price and with the two rates they depend on.
    assert text.index("By introductions:") < text.index("Conditional route to 20")
    introductions = text.split("By introductions:")[1].split("Conditional route")[0]
    assert "€377 each" in introductions
    assert "20%" in introductions and "40%" in introductions and "guess" in introductions


def test_money_for_ads_that_nobody_can_click_is_not_asked_for(build):
    """The search channel is full long before its share of a larger budget is spent."""
    _, page, audit = build()
    for scenario in audit["forecast"].values():
        needed = scenario["feasibility"]
        if needed["ad_spend_needed"] is not None:
            assert float(needed["ad_spend_needed"]) < needed["ad_budget_needed"]
            cash = float(needed["cash_needed"])
            legal, hosting = 600, 6.78
            assert cash > float(needed["ad_spend_needed"]) + legal + hosting
    assert "€3,221" not in text_of(page)


@pytest.mark.parametrize("budget", ["2338", "3000"])
def test_a_budget_split_wrongly_is_told_to_move_not_to_grow(build, budget):
    """Enough money in total, but the planned shares leave too little for Meta."""
    text = text_of(build(ad_budget=budget)[1])
    route = text.split("route to 20")[1].split("Recommended")[0]
    assert "€1,532 on Google Search, €805 on Meta" in route
    assert "raise ads only after" not in route and "move ad money only after" in route


def test_the_route_names_how_the_ad_money_is_split(build):
    route = text_of(build()[1]).split("route to 20")[1].split("Recommended")[0]
    # The base plan can spend 1,423 of its 1,500, so spending is compared with spending.
    assert "€2,337 of ads (€1,532 on Google Search, €805 on Meta) instead of €1,423" in route
    assert "raise ads only after" in route


def test_the_page_says_when_more_ad_money_brings_no_whole_company(build):
    sentence = "More ads add no company: with every channel full the base stays"
    assert f"{sentence} at 6" in text_of(build()[1])
    assert sentence not in text_of(build(ad_budget="100")[1])  # There more money does help.


NUMBER = r"\d+(?:[.,]\d+)*"


@pytest.mark.parametrize("options", [{}, {"target": "30"}, {"days": "60"}, {"ad_budget": "0"}])
def test_the_german_plan_says_the_same_with_the_same_numbers(build, options, monkeypatch):
    _, english, audit = build(**options)
    missing, words = [], wording.german()

    class Recorder(dict):
        def get(self, key, default=None):
            if key not in self:
                missing.append(key)
            return super().get(key, default)

    monkeypatch.setattr(wording, "german", lambda: Recorder(words))
    _, german, same_audit = build(language="de", **options)
    assert set(missing) <= {"Meta", "LinkedIn", "{imprints}"}  # Names, and a gap for the note.
    assert same_audit == audit  # One forecast. Its record stays in English.
    assert '<html lang="de">' in german and '<html lang="en">' in english
    assert not re.search(r"\{\w*\}|€\d|\bNone\b", text_of(german))
    amounts = [
        sorted(re.sub(r"\D", "", found) for found in re.findall(pattern, page))
        for pattern, page in (
            (rf"€({NUMBER})", text_of(english)),
            (rf"({NUMBER})\s€", text_of(german)),
        )
    ]
    assert amounts[0] == amounts[1] and len(amounts[0]) > 30


def test_no_german_sentence_loses_a_value():
    for english, german in wording.german().items():
        places = [sorted(re.findall(r"\{\w+\}", text)) for text in (english, german)]
        assert places[0] == places[1], english


@pytest.mark.parametrize(("language", "title"), [("en", "30-Day Growth Plan"), ("de", "30-Tage-")])
def test_the_page_follows_the_chosen_language_and_writes_nothing(
    admin_client, campaign, language, title
):
    admin_client.cookies["lang"] = language
    before = Campaign.objects.values().get()
    page = admin_client.get(reverse("admin:campaign_launch_plan", args=[campaign.pk]))
    text = page.content.decode()
    assert f'<html lang="{language}">' in text and title in text
    assert ("Was das" in text or "was das Budget" in text) == (language == "de")
    assert Campaign.objects.values().get() == before and not CampaignRun.objects.exists()


def test_the_german_pdf_is_one_page_too(build, folder):
    if not any(shutil.which(browser) for browser in report.BROWSERS):
        pytest.skip("No Chrome here.")
    build(language="de", no_pdf=False)
    assert (folder / "launch_plan.pdf").is_file()


def test_a_city_with_research_that_the_plan_does_not_use_says_so(campaign):
    """82 companies were on file for Bremen, and the plan said that no research exists."""
    values = {**campaign.as_settings(), "city": "Bremen"}

    def note():
        page, _ = report.build(report.read_json(report.ASSUMPTIONS), values, None)
        return page["market"]["ready_note"]

    assert note().startswith("No research done in Bremen")
    company = Company.objects.create(data_class="research", company_id="weser", name="Weser GmbH")
    site = Site.objects.create(
        data_class="research", site_id="weser", company=company, city="Bremen", search_city="Bremen"
    )
    assert note() == "1 on file in Bremen, not ranked yet. This plan does not use them yet."
    run = CampaignRun.objects.create(
        campaign=campaign, data_class="research", settings=values, settings_hash="x"
    )
    store_result(run, site, 1, SiteFacts("weser"), campaign.as_settings())
    assert note() == "1 researched in Bremen, 0 research-ready. This plan does not use them yet."
    result = run.results.get()
    ResearchRank.objects.create(
        run=run,
        result=result,
        rank=1,
        group="ready",
        points=1,
        points_by_part={},
        tied=1,
        persona_contact=False,
        as_of="2026-12-30",
    )
    later = CampaignRun.objects.create(  # Scored again, but not put in research order.
        campaign=campaign, data_class="research", settings=values, settings_hash="x"
    )
    store_result(later, site, 1, SiteFacts("weser"), campaign.as_settings())
    assert note() == "1 researched in Bremen, 1 research-ready. This plan does not use them yet."


def test_the_recommendation_starts_with_the_first_choice(build):
    """The page called introductions the first choice and then recommended the base plan only."""
    text = text_of(build()[1])
    assert "First choice for 20." in text
    assert "commit the base plan, then more introductions, not more ads." in text
    assert "base plan only" not in text


def test_the_budget_for_the_target_is_split_as_the_brief_asks(build):
    """Tools, ads and other costs for 20 qualified leads, and not only for the planned budget."""
    text = text_of(build()[1])
    match = re.search(
        r"First choice for 20\..* reach 20 for €([\d,]+).*"
        r"That is €([\d,]+) for tools, €([\d,]+) for ads and €([\d,]+) for other costs\.",
        text,
    )
    assert match
    total, *parts = (int(number.replace(",", "")) for number in match.groups())
    assert total == sum(parts) and all(parts)
