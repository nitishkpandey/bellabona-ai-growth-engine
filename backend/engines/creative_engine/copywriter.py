"""What a brief must contain and what an ad may say. No drawing and no files written.

These checks find known kinds of mistakes. They cannot prove that a text is true or well written,
so every creative still needs a person's review.
"""

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from django.core.exceptions import ValidationError

from crm.coverage import names_of, same_place
from inbound.models import identifier

SETTINGS = Path(__file__).parent / "settings"
FORMATS = ("static", "carousel", "video")
EXPERIMENT_TEXT = ("parent_creative_id", "changed_variable", "reason", "hypothesis")
LANGUAGES = ("de", "en")
CHANGEABLE = ("hook", "cta", "campaign")  # campaign: only the new price or button.
STORY_TEXT = ("story", "persona", "angle", "hook", "layout", "theme")
# Fields of each layout: how many texts it needs. None stands for one single text.
SCENES = {
    "notes": {"notes": (4, 8), "question": None},
    "plan": {"rooms": (4, 6), "table": None, "need": None, "contrast": None},
    "queue": {"queue": (4, 6), "clock": None, "wait": None, "question": None},
    "map": {
        "places": (5, 8),
        "here": None,
        "search": None,
        "result": None,
        "question": None,
        "answer": None,
    },
    "boxes": {"boxes": (4, 6), "lunch": None, "question": None, "missing": None, "answer": None},
    "fruit": {"advert": None, "perks": (4, 6), "tag": None, "question": None, "answer": None},
    "calendar": {
        "meetings": (4, 7),
        "lunch": None,
        "replies": (2, 2),
        "gap": None,
        "answer": None,
    },
    "rain": {"thoughts": (3, 3), "way": None, "answer": None},
    "receipt": {"receipts": (5, 8), "total": None, "question": None, "answer": None},
    "table": {"wishes": (4, 4), "answer": None},
}


class BriefProblem(Exception):
    """The brief cannot be read as a whole, so nothing is rendered."""


@dataclass(frozen=True)
class Creative:
    """One ad with everything needed to draw it. A carousel is one ad."""

    creative_id: str
    format: str
    platform: str
    story: str
    persona: str
    angle: str
    hook: str
    cta: str
    layout: str
    theme: str
    facts: list[str]
    scene: dict
    experiment: dict = field(default_factory=dict)  # Where a variant comes from.
    language: str = "de"
    replaces: str = ""  # The ID of the earlier ad that this one corrects.


def as_content(creative: Creative) -> dict:
    """The parts of an ad. German is not named, because the first ads were made without it."""
    parts = asdict(creative)
    del parts["replaces"]  # Nobody sees it in the ad.
    if creative.language == "de":
        del parts["language"]
    return parts


def load_settings(name: str, language: str = "de") -> dict:
    """The settings, with their texts and rules in the language of the ad."""
    found = json.loads((SETTINGS / f"{name}.json").read_text(encoding="utf-8"))
    if language != "de":
        found |= json.loads((SETTINGS / f"{name}.{language}.json").read_text(encoding="utf-8"))
    return found


def price_words(offer: dict, language: str = "de") -> str:
    low, high = (f"{offer[f'{end}_cents'] / 100:.2f}" for end in ("min", "max"))
    if language == "en":
        return f"€{low} to €{high}"
    return f"{low} bis {high} €".replace(".", ",")


def usual_cta(language: str, campaign_cta: str) -> str:
    """The campaign's button is German. Other languages have their own."""
    return campaign_cta if language == "de" else load_settings("brand", language)["cta"]


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _need(condition: object, message: str) -> None:
    if not condition:
        raise BriefProblem(message)


def _only(data: object, required: set[str], optional: set[str], where: str) -> dict:
    _need(isinstance(data, dict), f"{where}: an object is expected.")
    assert isinstance(data, dict)  # noqa: S101 - checked in the line above, for the type checker
    missing, unknown = required - set(data), set(data) - required - optional
    _need(not missing, f"{where}: missing {', '.join(sorted(missing))}.")
    _need(not unknown, f"{where}: unknown {', '.join(sorted(unknown))}.")
    return data


def _check_scene(layout: str, scene: object, where: str) -> dict:
    _need(layout in SCENES, f"{where}: unknown layout {layout}.")
    fields = SCENES[layout]
    scene = _only(scene, set(fields), set(), f"{where}, scene")
    for name, count in fields.items():
        value = scene[name]
        if count is None:
            _need(_is_text(value), f"{where}: {name} must be a text.")
        else:
            valid = isinstance(value, list) and all(map(_is_text, value))
            _need(valid, f"{where}: {name} must be a list of texts.")
            _need(count[0] <= len(value) <= count[1], f"{where}: {name} needs {count} texts.")
    return scene


def _check_experiment(experiment: object, key: str) -> None:
    where = f"{key}, experiment"
    details = _only(
        experiment, {*EXPERIMENT_TEXT, "metrics", "source", "simulated"}, {"hook_source"}, where
    )
    if "hook_source" in details:
        _need(
            details["changed_variable"] == "hook"
            and details["hook_source"] in ("written", "model"),
            f"{where}: invalid hook source.",
        )
    for name in (*EXPERIMENT_TEXT, "source"):
        _need(_is_text(details[name]), f"{where}: {name} must be a text.")
    _need(details["changed_variable"] in CHANGEABLE, f"{where}: unknown changed_variable.")
    _need(isinstance(details["metrics"], dict), f"{where}: metrics must be an object.")
    _need(isinstance(details["simulated"], bool), f"{where}: simulated must be true or false.")


def read_batch(path: Path, default_cta: str) -> tuple[str, list[Creative]]:
    """Read one story or a batch of stories. Any structural mistake stops the whole run."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BriefProblem(f"The brief {path.name} is not readable JSON.") from error
    if isinstance(data, dict) and "stories" not in data:
        data = {"batch": data.get("story"), "stories": [data]}
    data = _only(data, {"batch", "stories"}, set(), "Batch")
    _need(_is_text(data["batch"]), "Batch: the name must be a text.")
    _need(isinstance(data["stories"], list) and data["stories"], "Batch: stories are missing.")
    brand, formats = load_settings("brand"), load_settings("formats")
    found: list[Creative] = []
    for number, story in enumerate(data["stories"], 1):
        where = f"Story {number}"
        required = {*STORY_TEXT, "facts", "scene", "creatives"}
        story = _only(story, required, {"cta", "language"}, where)
        for name in STORY_TEXT:
            _need(_is_text(story[name]), f"{where}: {name} must be a text.")
        language = story.get("language", "de")
        _need(language in LANGUAGES, f"{where}: unknown language {language}.")
        cta = story.get("cta", usual_cta(language, default_cta))
        _need(_is_text(cta), f"{where}: cta must be a text.")
        _need(story["theme"] in brand["themes"], f"{where}: unknown theme {story['theme']}.")
        facts = story["facts"]
        valid = isinstance(facts, list) and len(facts) == 3 and all(map(_is_text, facts))
        _need(valid, f"{where}: exactly three facts are needed.")
        scene = _check_scene(story["layout"], story["scene"], where)
        _need(isinstance(story["creatives"], list), f"{where}: creatives must be a list.")
        _need(bool(story["creatives"]), f"{where}: creatives are missing.")
        for item in story["creatives"]:
            item = _only(
                item,
                {"creative_id", "format", "platform"},
                {"experiment", "replaces"},
                f"{where}, creative",
            )
            key = item["creative_id"]
            # The same rule as the request form, so every ID can be carried through.
            _need(_is_text(key) and len(key) <= 64, f"{where}: invalid creative_id.")
            try:
                identifier(key)
            except ValidationError as error:
                raise BriefProblem(f"{where}: invalid creative_id.") from error
            _need(item["format"] in FORMATS, f"{key}: unknown format {item['format']}.")
            _need(
                _is_text(item["platform"]) and item["platform"] in formats["platforms"],
                f"{key}: unknown platform {item['platform']}.",
            )
            earlier = item.get("replaces", "")
            valid = "replaces" not in item or _is_text(earlier) and earlier.lower() != key.lower()
            _need(valid, f"{key}: replaces must be the ID of an earlier ad.")
            if "experiment" in item:
                _check_experiment(item["experiment"], key)
            texts = {name: story[name] for name in STORY_TEXT}
            found.append(
                Creative(**item, **texts, cta=cta, facts=facts, scene=scene, language=language)
            )
    # File systems on macOS and Windows treat "A" and "a" as the same folder.
    keys = [creative.creative_id.lower() for creative in found]
    double = sorted({key for key in keys if keys.count(key) > 1})
    _need(not double, f"Duplicate creative_id: {', '.join(double)}.")
    return data["batch"], found


def _free_texts(creative: Creative) -> list[str]:
    scene = [
        v for value in creative.scene.values() for v in ([value] if _is_text(value) else value)
    ]
    return [creative.angle, creative.hook, creative.cta, *scene]


def check_copy(creative: Creative, campaign: dict, known_companies: set[str]) -> list[str]:
    """Reasons why this creative must not be made. An empty list means no known mistake."""
    language = creative.language
    brand, facts = load_settings("brand", language), load_settings("facts", language)
    reasons = []
    if creative.persona not in brand["personas"]:
        reasons.append(f"no approved wording for persona {creative.persona}")
    if creative.cta != usual_cta(language, campaign["offer"]["cta"]):
        if creative.cta not in brand["ctas"]:
            reasons.append("the call to action is not approved")
        elif creative.persona not in brand["ctas"][creative.cta]:
            reasons.append(f"the call to action does not fit the persona {creative.persona}")
    if campaign["locale"] != "de-DE" or campaign["offer"]["currency"] != "EUR":
        reasons.append("the wording only fits ads in Germany with prices in euros")
    reasons += [f"unknown fact {name}" for name in creative.facts if name not in facts["facts"]]
    delivered = any(same_place(campaign["city"], city) for city in facts["delivery_confirmed_in"])
    needed = [name for name in creative.facts if facts["facts"].get(name, {}).get("delivery")]
    if needed and not delivered:
        reasons.append(f"delivery in {campaign['city']} is not confirmed: fact {needed[0]}")
    for text in _free_texts(creative):
        reasons += [
            f"{rule['reason']}: {text}"
            for rule in facts["forbidden"]
            if re.search(rule["pattern"], text, 0 if rule.get("match_case") else re.I)
        ]
        if odd := set(re.findall(r"[^\x20-\x7eÄÖÜäöüßéèàç–…’€„“]", text)):
            reasons.append(f"characters the fonts may not have: {' '.join(sorted(odd))}")
        if left := set(re.findall(r"\{.*?\}|[{}]", text)) - {"{price}"}:
            reasons.append(f"unknown placeholder {', '.join(sorted(left))}")
        if any(re.search(rf"\b{re.escape(n)}\b", text, re.I) for n in known_companies):
            reasons.append(f"customer or company that is not confirmed: {text}")
        named = any(name.lower() in text.lower() for name in names_of(campaign["city"]))
        here = named and re.search(r"liefer|küche|koch|deliver|kitchen|cook", text, re.I)
        promised = re.search(
            r"\b(wir |ge)?liefer(n|t|ung(en)?)\b|\bdeliver(y|ies|s|ed)?\b", text, re.I
        )
        if not delivered and (here or promised):
            reasons.append(f"delivery in {campaign['city']} is not confirmed: {text}")
    return list(dict.fromkeys(reasons))


def texts_without_source(creative: Creative) -> list[str]:
    """Everything the ad shows that is neither a sourced fact nor an approved button or price.

    No rule can tell whether these texts are true, so a person gets them one by one.
    """
    texts = _free_texts(creative)
    ours = load_settings("brand", creative.language)["personas"]
    ours = ours.get(creative.persona)
    return list(dict.fromkeys([texts[1], *texts[3:], *([ours] if ours else [])]))


def registered_texts_without_source(words: dict) -> list[str]:
    """The same for a finished ad, from the words on its picture. See prepare()."""
    sourced = ("cta", "facts", "price_line", "name")
    own = {name: value for name, value in words.items() if name not in sourced}
    persona = own.pop("persona")
    parts = [value if isinstance(value, list) else [value] for value in own.values()]
    return list(dict.fromkeys([text for part in parts for text in part] + [persona]))


def check_spelling(creative: Creative) -> list[str]:
    """Simple slips only. Whether the text is good is for a person to judge."""
    rules = load_settings("facts", creative.language)["spelling"]
    return [
        f"{rule['reason']}: {text}"
        for text in _free_texts(creative)
        for rule in rules
        if re.search(rule["pattern"], text, re.I)
    ]


def find_duplicates(creatives: list[Creative]) -> dict[str, str]:
    """Ads that repeat an earlier one under another ID. Only the first one counts."""
    first: dict[str, str] = {}
    found = {}
    for creative in creatives:
        seen = {
            k: v
            for k, v in asdict(creative).items()
            if k not in ("creative_id", "platform", "experiment", "replaces")
        }
        for name in ("story", "angle"):  # Labels that nobody sees in the ad.
            del seen[name]
        key = " ".join(json.dumps(seen, sort_keys=True, ensure_ascii=False).casefold().split())
        if key in first:
            found[creative.creative_id] = f"the same ad as {first[key]}"
        first.setdefault(key, creative.creative_id)
    return found


def prepare(creative: Creative, campaign: dict) -> dict:
    """All texts of one ad with the campaign's price filled in."""
    price = price_words(campaign["offer"], creative.language)

    def fill(value):
        if isinstance(value, list):
            return [fill(item) for item in value]
        return value.replace("{price}", price)

    facts = load_settings("facts", creative.language)["facts"]
    brand = load_settings("brand", creative.language)
    return {
        "hook": fill(creative.hook),
        "cta": fill(creative.cta),
        "persona": fill(brand["personas"][creative.persona]),
        "facts": [fill(facts[name]["text"]) for name in creative.facts],
        "price_line": fill(facts["price"]["text"]),
        "name": brand["name"],
        **{name: fill(value) for name, value in creative.scene.items()},
    }
