"""Transparent lead scoring: a pure function of verified facts and campaign settings.

It does not read the database, so the same input always gives the same score.
Unknown or conflicting information earns zero and says so. A score measures how suitable a
site looks. It never means the company is interested, or that anyone may contact it.
"""

from dataclasses import dataclass, field

ELIGIBLE, REVIEW, EXCLUDE = "eligible", "review", "exclude"
GROUP_ORDER = {ELIGIBLE: 0, REVIEW: 1, EXCLUDE: 2}
SIGNALS_FOR_FULL_POINTS = 2
# Without these two there is no reason to sell lunch to the site, whatever its score.
REQUIRED_FOR_FIT = {"attendance", "lunch_gap"}


@dataclass(frozen=True)
class SiteFacts:
    """Verified facts about one location. None or "unknown" means nobody has confirmed it."""

    site_id: str
    is_research: bool = False
    agency_listing: bool | None = False
    industry: str = ""
    site_staff: int | None = None
    canteen: str = "unknown"  # unknown, yes, no, reported
    lunch_dissatisfied: bool | None = None
    attendance_confirmed: bool | None = None
    signal_types: tuple[str, ...] = ()
    verified_buyer: bool = False
    delivery_confirmed: bool | None = None
    genuine_interest: bool = False
    simulated_interest: bool = False
    closed: bool = False
    conflicts: tuple[str, ...] = ()
    notes: dict[str, str] = field(default_factory=dict)  # factor -> why a claim did not count


@dataclass(frozen=True)
class Score:
    site_id: str
    size: str
    eligibility: str
    eligibility_reasons: list[str]
    score: float
    factors: list[dict]
    low_priority: bool
    qualified: bool
    outbound_allowed: bool = False
    external_actions: int = 0


def _size(facts: SiteFacts, settings: dict) -> tuple[str, str]:
    low, high = settings["min_employees_at_site"], settings["max_employees_at_site"]
    if "site_staff" in facts.conflicts:
        return REVIEW, "Sources disagree on staff at this site"
    if facts.site_staff is None:
        return REVIEW, "Staff at this site is unknown; city or company totals do not count"
    if facts.site_staff < low:
        return EXCLUDE, f"{facts.site_staff} staff at this site is below the minimum of {low}"
    if high is not None and facts.site_staff > high:
        return EXCLUDE, f"{facts.site_staff} staff at this site is above the maximum of {high}"
    return "pass", f"{facts.site_staff} staff at this site is within the campaign range"


def score_site(facts: SiteFacts, settings: dict) -> Score:
    weights = settings["weights"]
    size, size_reason = _size(facts, settings)
    factors: list[dict] = []

    def add(name, status, reason, share=0.0, conflict_field=None):
        if conflict_field in facts.conflicts and conflict_field:
            status, reason, share = "conflict", "Sources disagree, so no points until reviewed", 0.0
        elif status == "unknown" and name in facts.notes:
            reason = facts.notes[name]
        factors.append(
            {
                "factor": name,
                "points": weights[name] * share,
                "max": weights[name],
                "status": status,
                "reason": reason,
            }
        )

    def add_flag(name, value, yes, no, unknown, conflict_field):
        if value is None:
            add(name, "unknown", unknown, conflict_field=conflict_field)
        elif value:
            add(name, "awarded", yes, 1.0, conflict_field)
        else:
            add(name, "not_met", no, conflict_field=conflict_field)

    size_status = {"pass": "awarded", REVIEW: "unknown", EXCLUDE: "not_met"}[size]
    add("local_size", size_status, size_reason, float(size == "pass"), "site_staff")

    # Verified dissatisfaction counts whether or not a canteen exists.
    if facts.lunch_dissatisfied:
        add(
            "lunch_gap",
            "awarded",
            "Verified dissatisfaction with the current lunch",
            1.0,
            "lunch_dissatisfaction",
        )
    elif facts.canteen == "no":
        add("lunch_gap", "awarded", "Verified: no canteen at this site", 1.0, "canteen")
    elif facts.canteen in ("yes", "reported"):
        add(
            "lunch_gap",
            "not_met",
            "A canteen is documented here and no lunch gap is verified",
            conflict_field="canteen",
        )
    else:
        add(
            "lunch_gap",
            "unknown",
            "Canteen status at this site is unknown; a group canteen elsewhere proves nothing",
            conflict_field="canteen",
        )

    add_flag(
        "attendance",
        facts.attendance_confirmed,
        "Meaningful on-site attendance is verified",
        "Verified on-site attendance is too low",
        "On-site attendance is unknown",
        "attendance",
    )

    wanted = set(settings["signal_types"])
    found = sorted(set(facts.signal_types) & wanted)
    if found:
        share = min(len(found), SIGNALS_FOR_FULL_POINTS) / SIGNALS_FOR_FULL_POINTS
        add(
            "signals",
            "awarded",
            f"Verified signal types, each counted once: {', '.join(found)}",
            share,
        )
    else:
        add("signals", "unknown", "No verified buying signal of a type this campaign tracks")

    if facts.verified_buyer:
        add("buyer", "awarded", "A relevant lunch buyer is verified", 1.0)
    else:
        add(
            "buyer",
            "unknown",
            "No verified lunch buyer; a public executive is only a possible contact",
        )

    add_flag(
        "delivery",
        facts.delivery_confirmed,
        "Delivery to this site is verified as feasible",
        "Delivery to this site is verified as not feasible",
        "Delivery feasibility is unknown",
        "delivery",
    )

    excluded, review = [], []
    if facts.closed:
        excluded.append("This office is closed")
    if facts.agency_listing:
        excluded.append("Agency listing on behalf of a client, not the actual employer site")
    if size == EXCLUDE:
        excluded.append(size_reason)
    if facts.agency_listing is None:
        review.append("Unknown or disputed whether this is an agency listing")
    if size == REVIEW:
        review.append(size_reason)
    if other := sorted(set(facts.conflicts) - {"site_staff"}):
        review.append(f"Conflicting evidence: {', '.join(other)}")
    if facts.industry and facts.industry not in settings["industries"]:
        review.append(f"Industry '{facts.industry}' is not one of the campaign's target industries")
    eligibility = EXCLUDE if excluded else REVIEW if review else ELIGIBLE

    # "Eligible" only means worth researching. Confirmed fit also needs proof of a real opportunity.
    awarded = {f["factor"] for f in factors if f["status"] == "awarded"}
    confirmed_fit = (
        eligibility == ELIGIBLE
        and REQUIRED_FOR_FIT.issubset(awarded)
        and facts.delivery_confirmed is not False
    )

    return Score(
        site_id=facts.site_id,
        size=size,
        eligibility=eligibility,
        eligibility_reasons=excluded + review or ["Meets every eligibility rule"],
        score=sum(f["points"] for f in factors),
        factors=factors,
        low_priority=facts.canteen in ("yes", "reported") and not facts.lunch_dissatisfied,
        # Fit, a verified buyer and real interest are all required. Simulated interest is ignored.
        qualified=(
            confirmed_fit and facts.verified_buyer and facts.genuine_interest and facts.is_research
        ),
    )


def rank_key(result: Score) -> tuple:
    """Eligible first, then score, then undocumented canteens, then stable ID for ties."""
    return (
        GROUP_ORDER[result.eligibility],
        -result.score,
        result.low_priority,
        result.site_id,
    )
