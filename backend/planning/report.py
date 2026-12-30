"""Turn a forecast into one printable page, its PDF and the list of assumptions behind it."""

import base64
import json
import re
import shutil
import subprocess
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string

from crm.coverage import same_place
from crm.examples import without_examples
from crm.language import decimal_mark, euros, is_german
from crm.models import CampaignRun, DataClass, Site
from discovery.models import ResearchRank

from .economics import (
    SCENARIOS,
    Forecast,
    Model,
    PlanProblem,
    if_cost_doubles,
    round_up,
    split,
)
from .wording import say

ASSUMPTIONS = settings.BASE_DIR / "planning" / "assumptions.json"
BROWSERS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
)
FILES = ("launch_plan.html", "launch_plan.pdf", "assumptions_audit.json")


NOT_RESEARCHED = {
    "ready_note": "No research done in {city}: no company, contact or volume is known.",
    "imprint_note": "Record the source of every address.",
    "gate": "Delivery to {city} is not confirmed. Confirm start date, area and capacity in "
    "week 1. Ads, letters and calls wait for that.",
}


def read_json(path: Path) -> dict:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except OSError as problem:
        raise PlanProblem(f"Cannot read {path}: {problem.strerror}.") from problem
    except ValueError as problem:
        raise PlanProblem(f"{path} is not valid JSON: {problem}.") from problem
    if not isinstance(content, dict):
        raise PlanProblem(f"{path} must contain one JSON object.")
    return content


def market_for(city: str, assumptions: dict) -> dict:
    """What was measured in this city. Another city's numbers are never borrowed."""
    for market in assumptions["markets"]:
        if same_place(market["city"], city):
            return market
    return {
        "city": city,
        "name": city,
        "discovered": None,
        "researched": 0,
        "ready": 0,
        "qualified": None,
        **{key: text.format(city=city) for key, text in NOT_RESEARCHED.items()},
    }


def _shown_market(market: dict) -> dict:
    """In the language of the page. The audit keeps the English wording."""
    texts = NOT_RESEARCHED if market["discovered"] is None else market
    shown = {key: say(texts[key], city=market["name"]) for key in NOT_RESEARCHED}
    runs = _runs(market["city"]) if market["discovered"] is None else []
    # A run that was only scored knows nobody as ready, so an ordered one is better.
    ordered = (run for run in runs if ResearchRank.objects.filter(run=run).exists())
    run = next(ordered, next(iter(runs), None))
    if run and run.results.exists():
        shown["ready_note"] = say(
            "{companies} researched in {city}, {ready} research-ready. "
            "This plan does not use them yet.",
            companies=run.results.values("site__company").distinct().count(),
            city=market["name"],
            ready=ResearchRank.objects.filter(run=run, group="ready")
            .values("result__site__company")
            .distinct()
            .count(),
        )
    elif market["discovered"] is None and (companies := _on_file(market["city"])):
        shown["ready_note"] = say(
            "{companies} on file in {city}, not ranked yet. This plan does not use them yet.",
            companies=companies,
            city=market["name"],
        )
    return {**market, "name": say(market["name"]), **shown}


def _on_file(city: str) -> int:
    """Real companies kept for a city that nobody has ranked yet."""
    sites = without_examples(Site.objects.filter(data_class=DataClass.RESEARCH), "site_id")
    offices = sites.values_list("search_city", "company")
    return len({company for place, company in offices if same_place(place, city)})


def _runs(city: str) -> list[CampaignRun]:
    """The newest first. Research records only: demonstration and simulated ones never count."""
    runs = CampaignRun.objects.filter(data_class=DataClass.RESEARCH)
    runs = without_examples(runs, "results__site_ref")
    return [run for run in runs if same_place(run.settings["city"], city)]


def qualified_so_far(city: str) -> int | None:
    """Different companies the CRM's own rule calls qualified, or None without a real run."""
    run = next(iter(_runs(city)), None)
    if run is None:
        return None
    return run.results.filter(qualified=True).values("site__company").distinct().count()


def euro(value: Decimal | int | None, places: int = 0) -> str:
    return say("undefined") if value is None else euros(value, places)


def whole_euros(parts: list[Decimal]) -> list[int]:
    """Round for display so that the printed parts add up to the printed total."""
    result, used, shown = [], Decimal(0), 0
    for part in parts:
        used += part
        until_here = int(used.quantize(Decimal(1), ROUND_HALF_UP))
        result.append(until_here - shown)
        shown = until_here
    return result


def count(value: Decimal | int | None) -> str:
    """A whole number, or one decimal for small expected values."""
    if value is None:
        return say("unknown")
    if value == int(value) or value >= 20:
        return decimal_mark(f"{value:,.0f}")
    return decimal_mark(f"{value:.1f}" if value >= Decimal("0.05") or not value else "<0.1")


def percent(value: Decimal) -> str:
    number = decimal_mark(f"{value * 100:.1f}".removesuffix(".0"))
    return number + ("\u00a0%" if is_german() else "%")


def _in_a_sentence(label: str) -> str:
    """The name of a cost between others. "Contingency (10%)" is made up while calculating."""
    name, bracket, share = label.partition(" (")
    if is_german():
        return say(name) + bracket + share.replace("%", "\u00a0%")
    return label.lower()


def _funnel(forecast: Forecast, assumptions: dict) -> list[dict]:
    outbound = assumptions["outbound"]
    reasons = {block["id"]: block["reason"] for block in assumptions["paid"]}
    reasons["referral"] = assumptions["referral"]["reason"]
    reasons |= {name: outbound[f"{name}_reason"] for name in ("letter", "call")}
    return [
        {
            "label": say(channel.label),
            "reason": say(reasons[channel.id]),
            "steps": [
                {
                    "name": say(stage.name),
                    "volume": count(stage.volume),
                    "share": None if stage.share is None else percent(stage.share),
                }
                for stage in channel.stages
            ],
            "needed": count(channel.needed),
            "limit": count(channel.limit),
            "beyond": channel.label in forecast.beyond_limits,
            "companies": count(channel.companies),
            "ad_cost": channel.ad_cost_per_lead,
        }
        for channel in forecast.channels
        if channel.stages[0].volume or channel.limit is None
    ]


def _shown_budget(forecast: Forecast) -> dict:
    """The budget in whole euros. Each group and each view adds up to the same total."""
    costs = forecast.costs
    total, tools, ads = (whole_euros([costs.total(group)])[0] for group in (None, "tools", "ads"))
    labour, own = (whole_euros([costs.total(kind=kind)])[0] for kind in ("labour", "in_kind"))
    lines = [line for line in costs.lines if line.group == "ads" and line.total]
    amounts = whole_euros([line.total for line in lines])
    return {
        "total": total,
        "tools": tools,
        "ads": [(say(line.label), part) for line, part in zip(lines, amounts, strict=True)],
        "other": total - tools - ads,
        "cash": total - labour - own,
        "labour": labour,
        "in_kind": own,
    }


def _weeks(model: Model, forecast: Forecast, words: dict) -> list[dict]:
    weeks = model.settings["weeks"]

    def shares(key):
        return [Decimal(str(week[key])) for week in weeks]

    costs = forecast.costs
    ads = split(costs.total("ads"), shares("ads"))
    tools = split(costs.total("tools"), shares("share"))
    other = split(costs.total("other"), shares("other"))
    spend = whole_euros([sum(parts, Decimal(0)) for parts in zip(ads, tools, other, strict=True)])
    shown_ads = whole_euros(ads)
    result, start = [], 1
    for i, (week, end) in enumerate(zip(weeks, model.phase_ends, strict=True)):
        result.append(
            {
                "title": say(week["title"]),
                "days": f"{start}-{end}",
                "spend": spend[i],
                "ads": shown_ads[i],
                **{key: say(week[key], **words) for key in ("do", "deliver", "decide")},
            }
        )
        start = end + 1
    return result


def _route(model: Model) -> dict:
    """The cheapest way to the target within the channels' limits, and what it depends on."""
    routes = {name: model.route(name) for name in ("base", "optimistic")}
    name = next((name for name, found in routes.items() if found.ad_budget is not None), None)
    if name is None:
        return {"most": routes["optimistic"].most}
    route, settings = routes[name], model.settings
    budget = route.ad_budget or 0
    ends = model.phase_ends
    paid = [c for c in route.forecast.channels if c.ad_spend]
    result = {
        "scenario": say(name),
        "ad_budget": budget,
        "ad_spend": route.forecast.costs.total("ads"),
        "spend": route.forecast.costs.total(),
        "cash": route.forecast.costs.total(kind="cash"),
        "planned_spend": model.forecast("base").costs.total("ads"),
        "split": ", ".join(
            say("{spend} on {channel}", spend=euro(c.ad_spend), channel=say(c.label)) for c in paid
        ),
        "more_ads": budget > model.ad_budget,
        # Enough money in total, but the planned shares would leave a channel too little.
        "only_move": route.forecast.costs.total("ads") <= model.ad_budget < budget,
    }
    if not paid:
        return result
    main = max(paid, key=lambda c: c.companies)
    block = next(b for b in settings["paid"] if b["id"] == main.id)
    first = Decimal(str(settings["weeks"][1]["ads"]))
    seen = model.forecast(name).channel(main.id).stages[0].volume * first
    clicks = round(seen)
    per_day = Decimal(main.limit or 0) / model.ad_days
    left = max(main.stages[0].volume - seen, Decimal(0))
    referral = settings["referral"]
    rates = main.rates[::-1]  # First stage first.
    enquiry = rates[0] * rates[1]
    broken = [x for x in model.broken_by_one_rate(name, Decimal(budget)) if x[2] < model.target]
    return result | {
        "channel": say(main.label),
        "price": euro(Decimal(str(block["cost_per_click_eur"][name])), 2),
        "rates": [percent(rate) for rate in rates],
        "introduced": percent(Decimal(str(referral["introduced"][name]))),
        "introduced_qualified": percent(Decimal(str(referral["qualified"][name]))),
        "values": len(broken),
        "gate_day": ends[1],
        "gate_clicks": clicks,
        "gate_enquiries": round_up(clicks * enquiry),
        "gate_introductions": round_up(10 * Decimal(str(referral["introduced"][name]))),
        "last_day": ends[1] + round_up(left / per_day) if per_day else None,
    }


def _introductions(model: Model) -> dict | None:
    """What the base case would need if customer introductions closed the whole gap."""
    forecast = model.by_introductions("base")
    if forecast is None:
        return None
    referral = forecast.channel("referral")
    return {
        "requests": referral.stages[0].volume,
        "planned": referral.limit,
        "companies": forecast.companies,
        "spend": forecast.costs.total(),
        "each": forecast.cost_per_lead,
        "split": whole_euros([forecast.costs.total(x) for x in ("tools", "ads", "other")]),
        "rates": [percent(rate) for rate in referral.rates[::-1]],  # First stage first.
    }


def _words(model: Model, forecast: Forecast, market: dict, minimum: dict) -> dict:
    """The computed values that the texts in the settings may use."""
    letter, referral = forecast.channel("letter").stages, forecast.channel("referral").stages
    paid = [c for c in forecast.channels if c.impressions is not None]
    clicks = sum((c.stages[0].volume for c in paid), Decimal(0))
    named = {c.id: c for c in paid if c.ad_spend}
    test, search = named.get(model.settings["message_test_channel"]), named.get("search")
    route = [x.total for x in forecast.costs.lines if x.id in ("letters", "letter_work")]
    route += [x.total for x in forecast.costs.lines if x.id == "introductions"]
    shares = [Decimal(str(week["ads"])) for week in model.settings["weeks"]]
    tested = sum(shares[:3], Decimal(0))  # Experiments end before the last phase.
    ends = model.phase_ends
    return {
        "city": market["name"],
        "ready": count(model.ready) if market["discovered"] is not None else say("all"),
        "suitable": count(round(letter[1].volume)),
        "letters": count(round(letter[2].volume)),
        "requests": count(referral[0].volume),
        "clicks_w2": count(round(clicks * shares[1])),
        "pause": euro(2 * search.ad_cost_per_lead)
        if search and search.ad_cost_per_lead
        else say("any budget"),
        "half": count(max(1, forecast.companies // 2)),
        "message_sample": say(
            "{spend} on {channel}, about {clicks} clicks",
            spend=euro(test.ad_spend * tested),
            channel=say(test.label),
            clicks=count(round(test.stages[0].volume * tested)),
        )
        if test
        else say("Not funded"),
        "ads_start": say("Start ads and the message test." if clicks else "No ads are funded."),
        "launch_day": ends[0] + 1,
        "learn_end": ends[2],
        "last_day": ends[3],
        "comparisons": count(round(sum((c.stages[1].volume for c in paid), Decimal(0)) * tested)),
        "route_cost": euro(sum(route, Decimal(0))),
        "min_impressions": count(minimum["impressions"]),
        "min_clicks": count(minimum["clicks"]),
        "significance": percent(Decimal(str(minimum["significance_level"]))),
        "min_leads": count(minimum["leads"]),
        "cost_ratio": decimal_mark(str(minimum["highest_cost_ratio"])),
        "imprints": market["imprint_note"],
    }


def build(assumptions: dict, campaign: dict, so_far: int | None) -> tuple[dict, dict]:
    """The page's content and the audit record, both from the same forecasts."""
    try:
        market = market_for(campaign["city"], assumptions)
        model = Model(assumptions, market)
        forecasts = {name: model.forecast(name) for name in SCENARIOS}
        base = forecasts["base"]
        ads = read_json(settings.BASE_DIR / "engines/creative_engine/feedback_settings.json")
        minimum = {
            **ads["minimum"],
            **{key: ads[key] for key in ("highest_cost_ratio", "significance_level")},
        }
        shown_market = _shown_market(market)
        words = _words(model, base, shown_market, minimum)
        experiments = [
            {key: say(text, **words) for key, text in item.items()}
            for item in assumptions["experiments"]
        ]
        monthly = base.costs.monthly(model.engines)
        if so_far is None:
            so_far = market["qualified"]
        page = {
            "campaign": campaign,
            "city": shown_market["name"],
            "market": shown_market,
            "days": model.days,
            "ad_days": model.ad_days,
            "target": model.target,
            "so_far": so_far,
            "base": base,
            "expected": count(base.expected),
            "shortfall": max(model.target - base.companies, 0),
            "ad_budget": model.ad_budget,
            "shown": _shown_budget(base),
            "route": _route(model),
            "introductions": _introductions(model),
            "largest": [
                (_in_a_sentence(line.label), line.total)
                for line in sorted(
                    (x for x in base.costs.lines if x.group == "other"), key=lambda x: -x.total
                )[:3]
            ],
            "engines": [(say(assumptions["engines"][key]), monthly[key]) for key in model.engines],
            "batch": sum(
                (x.monthly for x in base.costs.lines if x.engines and x.batch), Decimal(0)
            ),
            "engines_total": sum(monthly.values(), Decimal(0)),
            "hour": model.hour,
            "funnel": _funnel(base, assumptions),
            "unfunded": [
                c for c in base.channels if c.impressions == 0 and c.ad_cost_per_lead is not None
            ],
            "scenarios": {
                name: {"forecast": forecast, **model.feasibility(name)}
                for name, forecast in forecasts.items()
            },
            "days_for_target": model.days_for_target(base),
            "weeks": _weeks(model, base, words),
            "experiments": experiments,
            "compliance": [
                {
                    **rule,
                    "rule": say(rule["rule"]),
                    "law": say(rule["law"]),
                    "handling": say(rule["handling"], **words),
                }
                for rule in assumptions["compliance"]
            ],
            "doubled": if_cost_doubles(base.costs.total(), base.companies, model.target),
            "doubling": say(assumptions["doubling"]),
            "recovery": say(assumptions["recovery"]),
            "risks": [say(risk, **words) for risk in assumptions["risks"]],
        }
    except KeyError as problem:
        raise PlanProblem(f"The settings lack the value {problem}.") from problem
    except (TypeError, AttributeError, IndexError, ValueError) as problem:
        raise PlanProblem(f"The settings have an unexpected shape: {problem}.") from problem
    return page, _audit(assumptions, campaign, market, model, forecasts, so_far)


def _audit(assumptions, campaign, market, model, forecasts, so_far) -> dict:
    """Every number used, with its kind and source, next to every result."""
    used: dict[str, list] = {}

    def collect(value, path):
        if isinstance(value, dict):
            kind = value.get("basis") if "basis" in value else value.get("kind")
            if "why" in value and kind:
                entry = {"value": path, **{k: v for k, v in value.items() if k != "id"}}
                used.setdefault(kind, []).append(entry)
                return
            for key, inner in value.items():
                collect(inner, f"{path}.{value['id']}.{key}" if "id" in value else f"{path}.{key}")
        elif isinstance(value, list):
            for inner in value:
                name = inner.get("id") if isinstance(inner, dict) else None
                collect(inner, f"{path}.{name}" if name and "why" in inner else path)

    collect({k: v for k, v in assumptions.items() if k not in ("markets", "sources")}, "plan")
    return {
        "labels": {
            "measured": "counted in this project",
            "benchmark": "published by others, not about this company",
            "price": "published price",
            "hypothesis": "our own estimate, unverified",
            "forecast": "calculated here, nothing has happened yet",
        },
        "campaign": {
            "version": campaign.get("version"),
            "city": campaign["city"],
            "min_employees_at_site": campaign.get("min_employees_at_site"),
            "persona": campaign.get("persona"),
        },
        "plan": assumptions["plan"],
        "measured": {"market": market, "qualified_so_far": so_far},
        "assumptions": used,
        "forecast": {
            name: {
                "expected_before_rounding": f.expected.quantize(Decimal("0.01")),
                "qualified_companies": f.companies,
                "total_spend": f.costs.total(),
                "cost_per_qualified_lead": f.cost_per_lead,
                "unspent_ad_budget": f.unspent_ads,
                "feasibility": model.feasibility(name),
                "spend_for_target_if_channels_had_no_limit": f.target_spend,
                "cost_per_lead_if_channels_had_no_limit": f.target_cost_per_lead,
                "companies_to_discover_for_target": f.companies_to_discover,
                "companies_to_discover_by_letters_alone": f.discover_by_post_alone,
                "most_possible": f.most_possible,
                "channels_beyond_their_limit_at_target": f.beyond_limits,
                "monthly_cost_per_engine": f.costs.monthly(model.engines),
                "costs": [vars(line) for line in f.costs.lines],
                "channels": [
                    {
                        "channel": c.id,
                        "stages": {s.name: s.volume.quantize(Decimal("0.01")) for s in c.stages},
                        "impressions": c.impressions,
                        "ad_cost_per_lead": c.ad_cost_per_lead,
                        "first_stage_needed_for_target": c.needed,
                        "first_stage_limit": c.limit,
                    }
                    for c in f.channels
                ],
            }
            for name, f in forecasts.items()
        },
        "sources": assumptions["sources"],
    }


def render(page: dict) -> str:
    font = (settings.BASE_DIR / "creative" / "assets" / "Figtree.ttf").read_bytes()
    return render_to_string(
        "planning/launch_plan.html", {**page, "font": base64.b64encode(font).decode()}
    )


def print_pdf(html: Path, pdf: Path, browser: str | None = None) -> int:
    """Print with the installed Chrome, which gets no network, and return the number of pages."""
    program = next(
        (found for b in ([browser] if browser else BROWSERS) if (found := shutil.which(b))), None
    )
    if program is None:
        raise PlanProblem("Chrome was not found. Name it with --browser, or use --no-pdf.")
    with tempfile.TemporaryDirectory() as profile:
        command = [
            program,
            "--headless",
            "--disable-gpu",
            "--no-first-run",
            "--disable-background-networking",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            f"--user-data-dir={profile}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf}",
            html.as_uri(),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=60)  # noqa: S603 - fixed program and arguments
        except (subprocess.SubprocessError, OSError) as problem:
            raise PlanProblem(f"Chrome could not print the PDF: {problem}") from problem
    if not pdf.is_file():
        raise PlanProblem("Chrome finished without writing a PDF.")
    return len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes()))


def write(page: dict, audit: dict, folder: Path, pdf: bool = True, browser: str | None = None):
    """Replace all files together. After a problem the folder keeps the previous, matching set."""
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".new-") as work:
        html, paper, record = (Path(work) / name for name in FILES)
        html.write_text(render(page), encoding="utf-8")
        text = json.dumps(audit, ensure_ascii=False, indent=1, default=_plain)
        record.write_text(text + "\n", encoding="utf-8")
        if pdf and (pages := print_pdf(html, paper, browser)) != 1:
            raise PlanProblem(f"The report needs {pages} pages instead of one. Shorten its texts.")
        for name in FILES:
            if (Path(work) / name).exists():
                (Path(work) / name).replace(folder / name)
            else:
                (folder / name).unlink(missing_ok=True)  # An old PDF would show old numbers.


def _plain(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value).__name__)
