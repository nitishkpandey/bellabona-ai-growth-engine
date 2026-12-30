"""Why a company stands where it does: the facts that earned points and what cost most.

Saved with the ranking of a run, so it never changes afterwards. A text is kept in English with its
values apart, so that the page can show it in German too. It names roles, never people.
"""

from engines.lead_engine.names import hide_page, with_last_names

# The name of each part of the points, and the weight of the campaign that it takes.
WEIGHTS = {
    "headcount": "local_size",
    "local_contact": "buyer",
    "current_signal": "signals",
    "lunch_gap": "lunch_gap",
    "attendance": "attendance",
    "address": "delivery",
}


def explain(company: str, facts: list[dict], earned: dict, weights: dict, found: dict) -> dict:
    """`found` holds what the ranking made of the facts, `earned` the points of each part."""
    people = with_last_names(f.get("person", "") for f in facts)
    staff, contact, signals = found["staff"], found["contact"], found["signals"]
    role = {"role": contact["role"]}
    texts = {
        "headcount": ("{number} staff at this office", {"number": staff["staff"]}),
        "local_contact": ("the campaign's contact is known: {role}", role)
        if found["persona_contact"]
        else ("another contact is known: {role}", role),
        "lunch_gap": ("no canteen here, or a documented lunch gap", {}),
        "attendance": ("on-site work is documented", {}),
        "address": ("the address stands on a source page", {}),
    }
    pages = {
        "headcount": (staff["staff_url"], staff["staff_date"]),
        "local_contact": (contact["contact_url"], ""),
        "lunch_gap": _page(facts, ("lunch_gap", "yes"), ("canteen", "no")),
        "attendance": _page(facts, ("attendance", "yes")),
        "address": (found["address"], ""),
    }
    rows = [
        _fact(part, earned[part], weights, *texts[part], *pages[part])
        for part in texts
        if earned[part] > 0
    ]
    for kind, f in signals.items():
        seen = f["published"] or str(f["checked_on"])
        text = (
            "current signal: {kind}, {date}"
            if f["published"]
            else ("current signal: {kind}, listed on {date}")
        )
        share = earned["current_signal"] / len(signals)
        values = {"kind": kind, "date": seen}
        rows.append(_fact("current_signal", share, weights, text, values, f["source_url"], ""))
    for row in rows:
        row["source"] = hide_page(row["source"], people, company)
    lost = {part: weights[name] - earned[part] for part, name in WEIGHTS.items()}
    lost["lunch_gap"] -= earned["documented canteen"]  # Taken off on top.
    return {
        "facts": sorted(rows, key=lambda row: -row["points"]),
        # Nothing matters more than an office that will be gone.
        "gaps": [
            *_closing(found["closes"]),
            *sorted(_gaps(found, lost), key=lambda gap: -gap["lost"]),
        ],
    }


def _page(facts: list[dict], *wanted: tuple[str, str]) -> tuple[str, str]:
    for field, value in wanted:
        for f in facts:
            if f["field"] == field and value == f["value"] and f["scope"] == "site":
                return f["source_url"], f["published"]
    return "", ""


def _fact(part, points, weights, text, values, source, date) -> dict:
    date = "" if date == "undated" else date
    row = {"factor": WEIGHTS[part], "points": round(points, 2), "max": weights[WEIGHTS[part]]}
    return {**row, "text": text, "values": values, "source": source, "date": date}


def _gaps(found: dict, lost: dict) -> list[dict]:
    if found["canteen"] == "yes" and lost["lunch_gap"]:
        lunch = "a canteen is documented here"
    elif found["canteen"] == "conflict":
        lunch = "sources disagree on a canteen here"
    elif found["canteen_elsewhere"]:
        lunch = "the company has a canteen, but not known whether here"
    else:
        lunch = "canteen and lunch situation unknown"
    size = {
        "missing": "number of staff at this office unknown",
        "pass": "the number of staff here is not certain",
    }.get(found["staff"]["verdict"], "the number of staff here is not proven")
    texts = {
        "headcount": size,
        "local_contact": "nobody known who is responsible as {persona}",
        "current_signal": "only one current buying signal"
        if found["signals"]
        else "no current buying signal",
        "lunch_gap": lunch,
        "attendance": {
            "no": "few office days are documented",
            "conflict": "sources disagree on office days",
        }.get(found["attendance"], "office days unknown"),
        "address": "the address stands on no source page",
    }
    return [
        {
            "factor": WEIGHTS[part],
            "lost": round(lost[part], 2),
            "text": text,
            "values": {"persona": found["persona"]} if part == "local_contact" else {},
        }
        for part, text in texts.items()
        if lost[part] > 0
    ]


def _closing(day: str) -> list[dict]:
    text = "this office will close: {day}"
    return [{"factor": "delivery", "lost": 0, "text": text, "values": {"day": day}}] * bool(day)
