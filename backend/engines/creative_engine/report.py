"""Files for people: the results, the recommendations, the next brief and one readable page."""

import csv
import json
from collections import Counter
from pathlib import Path

from django.conf import settings as project
from django.template.loader import render_to_string

from creative.models import CreativeVersion, PerformanceResult
from engines.creative_engine.feedback import (
    COUNTS,
    add_up,
    calculate_metrics,
    load_settings,
    recommend,
)
from engines.creative_engine.regeneration import Plan
from engines.lead_engine.export import safe_cell

from .results import COLUMNS, load_performance

SIMULATED = (
    "SIMULATED: invented numbers for a demonstration. No ad was shown and no money was spent."
)
REPORTED = "Imported results. Not verified against the ad platform."


def judged(version: CreativeVersion) -> list[dict]:
    """The results of one ad and what they suggest, for each source.

    It is judged with the other ads of the same source, but only its own line is returned.
    SettingsProblem if the experiment settings cannot be used.
    """
    found, own = [], PerformanceResult.objects.filter(version=version)
    for source in sorted(set(own.values_list("source", flat=True))):
        ads, simulated = load_performance(source)
        rows = recommend(ads, load_settings())
        row = next(row for row in rows if row["ad"].variant_id == version.variant_id)
        found.append(
            {
                "source": source,
                "simulated": simulated,
                "note": SIMULATED if simulated else REPORTED,
                "impressions": row["ad"].impressions,
                "clicks": row["ad"].clicks,
                "leads": row["ad"].leads,
                "recommendation": row["recommendation"],
                "reason": row["reason"],
            }
        )
    return found


def experiment_folder(name: str) -> Path:
    """One folder per source name, which only holds letters, digits, hyphens and underscores."""
    folder = project.VAR_DIR / "experiments" / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        table = csv.DictWriter(handle, columns)
        table.writeheader()
        for row in rows:
            table.writerow({name: safe_cell(row[name]) for name in columns})


def _performance_rows(source: str) -> list[dict]:
    return [
        {
            "creative_id": result.version.creative_id,
            "variant_id": result.version.variant_id,
            "platform": result.version.platform,
            "period_start": result.period_start.isoformat(),
            "period_end": result.period_end.isoformat(),
            "impressions": result.impressions,
            "clicks": result.clicks,
            "spend_eur": None if result.spend_cents is None else f"{result.spend_cents / 100:.2f}",
            "leads": result.leads,
            "qualified_leads": result.qualified_leads,
            "source": result.source,
            "simulated": "yes" if result.simulated else "no",
        }
        for result in PerformanceResult.objects.filter(source=source).select_related("version")
    ]


def _show(name: str, value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"{value:.2%}" if name.endswith("_rate") else f"{value:.2f} €"


def write_report(
    folder: Path,
    source: str,
    simulated: bool,
    rows: list[dict],
    plan: Plan,
    settings: dict,
    pictures: dict[str, str],
) -> None:
    label = SIMULATED if simulated else REPORTED
    write_csv(folder / "performance.csv", COLUMNS, _performance_rows(source))
    totals = add_up([row["ad"] for row in rows])
    recommendations = [
        {
            "creative_id": row["ad"].creative_id,
            "variant_id": row["ad"].variant_id,
            "group": row["group"],
            "simulated": "yes" if simulated else "no",
            "recommendation": row["recommendation"],
            "reason": row["reason"],
            "comparison": row["comparison"]["kind"] if row["comparison"] else "none",
            "compared_with": " ".join(row["comparison"]["against"]) if row["comparison"] else "",
            **{k: None if v is None else round(v, 4) for k, v in row["metrics"].items()},
        }
        for row in rows
    ]
    write_csv(folder / "recommendations.csv", tuple(recommendations[0]), recommendations)
    summary = {
        "note": label,
        "source": source,
        "simulated": simulated,
        "ads": len(rows),
        "totals": {name: totals[name] for name in COUNTS},
        "metrics": calculate_metrics(totals),
        "recommendations": dict(sorted(Counter(r["recommendation"] for r in rows).items())),
        "settings": settings,
        "next_batch": plan.variants,
        "notes": plan.notes,
    }
    for name, content in (("performance_summary", summary), ("next_batch", plan.brief)):
        text = json.dumps(content, ensure_ascii=False, indent=2)
        (folder / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    names = list(rows[0]["metrics"])
    page = render_to_string(
        "creative/performance.html",
        {
            **summary,
            "totals": [(name.replace("_", " "), totals[name]) for name in COUNTS],
            "names": [name.replace("_", " ") for name in names],
            "overall": [_show(name, summary["metrics"][name]) for name in names],
            "rows": [
                {**row, "shown": [_show(name, row["metrics"][name]) for name in names]}
                for row in rows
            ],
            "variants": [
                {**item, "picture": pictures.get(item["creative_id"])} for item in plan.variants
            ],
        },
    )
    (folder / "report.html").write_text(page, encoding="utf-8")
