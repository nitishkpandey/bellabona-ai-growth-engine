"""Choose which ads to develop further and change exactly one thing in each.

An ad with an old price or button is brought up to date first and tested again after that.

The local model may only suggest hooks. Fixed rules decide which ads continue, what is changed,
which suggestion is allowed and when an ID is new.
"""

import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path

from core.llm.local_model import ModelProblem, ask_model
from creative.models import CreativeVersion, PerformanceResult
from engines.creative_engine.copywriter import Creative, check_copy, check_spelling, usual_cta
from engines.creative_engine.copywriter import load_settings as load_creative_settings
from engines.creative_engine.results import visible_content

from .feedback import SHARES, divide, needed_sample

HERE = Path(__file__).parent
SCHEMA = {
    "type": "object",
    "properties": {"hooks": {"type": "array", "items": {"type": "string"}, "maxItems": 10}},
    "required": ["hooks"],
}


@dataclass
class Plan:
    """The next brief, and an account of how each variant came about."""

    brief: dict
    variants: list[dict]
    notes: list[str]


def rank_parents(rows: list[dict], settings: dict) -> list[dict]:
    """Best recommendation first, then the largest lead over the comparison, then the ID."""
    wanted = settings["next_batch"]["parents"]

    def order(row: dict) -> tuple:
        compared = row["comparison"]
        difference = compared["difference"] if compared else None
        place = wanted.index(row["recommendation"])
        return place, difference is None, -(difference or 0), row["ad"].creative_id

    return sorted((row for row in rows if row["recommendation"] in wanted), key=order)


def choose_variables(row: dict, settings: dict) -> list[str]:
    """What to change, first choice first: whatever belongs to the weakest rate."""
    plan = settings["next_batch"]
    compared = row["comparison"]
    ratios = {}
    if compared:
        for metric in plan["change_for_weak_metric"]:
            ratio = divide(row["metrics"][metric], compared["metrics"][metric])
            if ratio is not None and ratio < 1:
                ratios[metric] = ratio
    weak = sorted(ratios, key=lambda metric: (ratios[metric], metric))
    found = [plan["change_for_weak_metric"][metric] for metric in weak]
    return list(dict.fromkeys([*found, plan["usual_change"]]))


def suggest_hooks(ad: Creative, ai: dict, settings: dict) -> list[str]:
    """Ask the model on this computer. Its answer is untrusted text."""
    limits = settings["model"]
    if ad.language == "en":
        user = f"Idea: {ad.angle}\nCurrent headline: {ad.hook}\nAudience: {ad.persona}\n"
        user += f"Write {limits['suggestions']} other headlines."
    else:
        user = f"Idee: {ad.angle}\nBisherige Überschrift: {ad.hook}\nZielgruppe: {ad.persona}\n"
        user += f"Schreibe {limits['suggestions']} andere Überschriften."
    system = (HERE / f"hook_prompt_{ad.language}.txt").read_text(encoding="utf-8")
    try:
        hooks = json.loads(ask_model(ai, system, user, SCHEMA, 400, limits["timeout_s"]))["hooks"]
    except (ValueError, TypeError, KeyError) as error:
        raise ModelProblem("The model's answer has the wrong form.") from error
    if not isinstance(hooks, list) or not all(isinstance(hook, str) for hook in hooks):
        raise ModelProblem("The model's answer has the wrong form.")
    return [" ".join(hook.split()) for hook in hooks]


def check_hook(
    ad: Creative, hook: str, campaign: dict, companies: set[str], longest: int
) -> list[str]:
    """The rules of every ad, and stricter ones for new hooks: short and without any number."""
    changed = replace(ad, hook=hook)
    reasons = check_copy(changed, campaign, companies) + check_spelling(changed)
    if not hook or len(hook) > longest:
        reasons.append(f"a hook needs 1 to {longest} characters")
    if any(sign.isdigit() for sign in hook) or "{" in hook:
        reasons.append("a new hook may not bring in numbers")
    return reasons


def _written_hooks(story: str, language: str) -> list[str]:
    catalog = json.loads((HERE / "hooks.json").read_text(encoding="utf-8"))
    return catalog["stories" if language == "de" else f"stories_{language}"].get(story, [])


def _written_version(version: CreativeVersion) -> bool:
    """Trace button-only changes back to the hook that they kept."""
    while version.parent is not None:
        if version.experiment["changed_variable"] == "hook":
            # Older experiments recorded the source only in the report.
            return version.experiment.get("hook_source") != "model" and version.content[
                "hook"
            ] in _written_hooks(version.story, version.language)
        version = version.parent
    return True


def _find_hook(
    ad: Creative,
    used: set[str],
    campaign: dict,
    companies: set[str],
    settings: dict,
    use_model: bool,
    notes: list[str],
) -> tuple[str, str, str | None] | None:
    """The first usable hook and where it comes from. The written list is the fallback."""
    sources = [("written", "written alternative", lambda: _written_hooks(ad.story, ad.language))]
    if use_model:
        model = campaign["ai"]["model"]
        sources.insert(
            0,
            ("model", f"local model {model}", lambda: suggest_hooks(ad, campaign["ai"], settings)),
        )
    for source, origin, find in sources:
        try:
            hooks = find()
        except ModelProblem as problem:
            notes.append(f"{ad.creative_id}: {problem} The written alternatives are used.")
            continue
        for hook in hooks:
            if hook.casefold() in used:
                continue
            reasons = check_hook(
                ad, hook, campaign, companies, settings["next_batch"]["longest_hook"]
            )
            if not reasons:
                return hook, origin, source
            notes.append(f"{ad.creative_id}: {origin} refused, {'; '.join(reasons)}")
    return None


def _as_creative(version: CreativeVersion) -> Creative:
    content = {key: value for key, value in version.content.items() if key != "words"}
    return Creative(creative_id=version.creative_id, **content)


def _new_value(
    parent: CreativeVersion, variable: str, campaign: dict, companies: set[str], **options
) -> tuple[str, str, str | None] | None:
    """A value that has no results yet. A variant still waiting for its test is taken first."""
    if not options["use_model"] and variable == "cta" and not _written_version(parent):
        return None
    waiting = CreativeVersion.objects.filter(
        parent=parent, results=None, experiment__changed_variable=variable
    )
    ad = _as_creative(parent)
    for version in waiting:
        if not options["use_model"] and variable == "hook" and not _written_version(version):
            continue
        value = version.content[variable]
        if not check_copy(replace(ad, **{variable: value}), campaign, companies):
            return (
                value,
                "untested variant from an earlier batch",
                version.experiment.get("hook_source"),
            )
    family = CreativeVersion.objects.filter(
        story=parent.story, format=parent.format, platform=parent.platform, persona=parent.persona
    )
    used = {v.content[variable].casefold() for v in family if v.language == parent.language}
    if variable == "hook":
        return _find_hook(ad, used, campaign, companies, **options)
    allowed = [
        usual_cta(ad.language, campaign["offer"]["cta"]),
        *load_creative_settings("brand", ad.language)["ctas"],
    ]
    for cta in allowed:
        if cta.casefold() not in used and not check_copy(replace(ad, cta=cta), campaign, companies):
            return cta, "configured call to action", None
    return None


def _renew(parent: CreativeVersion, campaign: dict) -> Creative | None:
    """The same ad with today's price, button and approved wording, or None if nothing differs."""
    ad = _as_creative(parent)
    brand = load_creative_settings("brand", ad.language)
    if ad.persona not in brand["ctas"].get(ad.cta, []):
        ad = replace(ad, cta=usual_cta(ad.language, campaign["offer"]["cta"]))
    return None if visible_content(ad, campaign) == parent.content else ad


def _changed_words(old: dict, new: dict) -> tuple[str, str]:
    """The finished texts that differ, before and after."""
    names = [name for name, value in new["words"].items() if old["words"].get(name) != value]
    before, after = (
        [v for n in names for v in (w[n] if isinstance(w[n], list) else [w[n]])]
        for w in ({**dict.fromkeys(names, ""), **old["words"]}, new["words"])
    )
    pairs = [(b, a) for b, a in zip(before, after, strict=False) if b != a]
    return "; ".join(dict.fromkeys(b for b, _ in pairs)), "; ".join(
        dict.fromkeys(a for _, a in pairs)
    )


def variant_name(parent_id: str, variable: str, value: str) -> str:
    """The same change always gets the same ID, another change another one."""
    text = json.dumps([parent_id, variable, value], ensure_ascii=False)
    return f"{parent_id[:55]}-{hashlib.sha256(text.encode()).hexdigest()[:8]}"


def plan_next_batch(
    rows: list[dict],
    source: str,
    simulated: bool,
    campaign: dict,
    companies: set[str],
    settings: dict,
    use_model: bool = True,
) -> Plan:
    """A brief for the existing renderer. Every variant differs from its parent in one thing."""
    limits, notes = settings["next_batch"], []
    stories, variants, per_story = [], [], {}
    for row in rank_parents(rows, settings):
        if len(variants) == limits["variants"]:
            break
        perf = row["ad"]
        if per_story.get(perf.story, 0) == limits["per_story"]:
            continue
        parent = CreativeVersion.objects.get(creative_id=perf.creative_id)
        if ad := _renew(parent, campaign):
            # A new price next to a new hook would be two changes, so this comes first and alone.
            content = visible_content(ad, campaign)
            key = variant_name(perf.creative_id, "campaign", json.dumps(content, sort_keys=True))
            if reasons := check_copy(ad, campaign, companies):
                notes.append(f"{perf.creative_id}: cannot be renewed, {'; '.join(reasons)}")
                continue
            if PerformanceResult.objects.filter(version__creative_id=key).exists():
                notes.append(f"{perf.creative_id}: use the results of its renewal {key}.")
                continue
            experiment = {
                "parent_creative_id": perf.creative_id,
                "changed_variable": "campaign",
                "reason": "The price, button or approved wording changed since this ad was made.",
                "hypothesis": "None. The ad is brought up to date, later tests start from it.",
                "metrics": {},
                "source": source,
                "simulated": simulated,
            }
            before, after = _changed_words(parent.content, content)
            stories.append(_story(ad, key, experiment))
            variants.append(
                {
                    "creative_id": key,
                    "origin": "renewed, because the price, button or approved wording changed",
                    "old_value": before,
                    "new_value": after,
                    **experiment,
                }
            )
            per_story[perf.story] = per_story.get(perf.story, 0) + 1
            continue
        for variable in choose_variables(row, settings):
            found = _new_value(
                parent,
                variable,
                campaign,
                companies,
                settings=settings,
                use_model=use_model,
                notes=notes,
            )
            if found:
                break
            notes.append(f"{perf.creative_id}: there is no unused {variable}.")
        else:
            continue
        value, origin, hook_source = found
        key = variant_name(perf.creative_id, variable, value)
        experiment = _describe(row, variable, source, simulated, settings)
        if hook_source:
            experiment["hook_source"] = hook_source
        ad = replace(_as_creative(parent), **{variable: value})
        stories.append(_story(ad, key, experiment))
        variants.append(
            {
                "creative_id": key,
                "origin": origin,
                "old_value": parent.content[variable],
                "new_value": value,
                **experiment,
            }
        )
        per_story[perf.story] = per_story.get(perf.story, 0) + 1
    if len(variants) < limits["variants"]:
        notes.append(f"Only {len(variants)} of {limits['variants']} variants were possible.")
    return Plan({"batch": f"next after {source}", "stories": stories}, variants, notes)


def _story(ad: Creative, key: str, experiment: dict) -> dict:
    """One ad in the form of a brief."""
    return {
        **({} if ad.language == "de" else {"language": ad.language}),
        **{k: getattr(ad, k) for k in ("story", "persona", "angle", "hook", "cta")},
        **{k: getattr(ad, k) for k in ("layout", "theme", "facts", "scene")},
        "creatives": [
            {
                "creative_id": key,
                "format": ad.format,
                "platform": ad.platform,
                "experiment": experiment,
            }
        ],
    }


def _describe(row: dict, variable: str, source: str, simulated: bool, settings: dict) -> dict:
    perf, compared = row["ad"], row["comparison"]
    metric = next(
        (m for m, v in settings["next_batch"]["change_for_weak_metric"].items() if v == variable),
        settings["primary_metric"],
    )
    name, lift = metric.replace("_", " "), settings["smallest_relevant_difference"]
    ratio = divide(row["metrics"][metric], compared["metrics"][metric]) if compared else None
    if ratio is None:
        why = f"There is no comparison for the {name} yet"
    else:
        side = "below" if ratio < 1 else "not below"
        why = f"The {name} is {side} the comparison ({ratio:.2f} times)"
    count, base = SHARES[metric]
    return {
        "parent_creative_id": perf.creative_id,
        "changed_variable": variable,
        "reason": f"{row['recommendation']}: {row['reason']} {why}, so the {variable} is changed.",
        "hypothesis": (
            f"With only the {variable} changed, the {name} is at least {lift:.0%} higher than that "
            f"of {perf.creative_id}, shown at the same time and place to the same audience."
        ),
        "metrics": {
            "recommendation": row["recommendation"],
            **{field: getattr(perf, field) for field in ("impressions", "clicks", "leads")},
            "qualified_leads": perf.qualified_leads,
            "spend_eur": None if perf.spend_cents is None else perf.spend_cents / 100,
            **row["metrics"],
            "test_metric": metric,
            "counted_per": base,
            f"{base}_needed_per_ad": needed_sample(
                divide(getattr(perf, count), getattr(perf, base)),
                lift,
                settings["significance_level"],
            ),
        },
        "source": source,
        "simulated": simulated,
    }
