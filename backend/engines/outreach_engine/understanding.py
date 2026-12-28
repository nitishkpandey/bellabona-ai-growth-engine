"""Ask the local language model what a prospect meant. Its answer is only a suggestion.

The model sorts one statement into known categories. It never writes a reply, and the rules in
engines/outreach_engine decide what follows. Anything unexpected in its answer is refused here.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from core.llm.local_model import ModelProblem, ask_model

PROMPTS = Path(__file__).parent / "copy"
ASKED = {"de": "Frage: {} Antwort: {}", "en": "Question: {} Answer: {}"}
INTENTS = [
    "answer",
    "has_canteen",
    "too_expensive",
    "confirm",
    "decline_slot",
    "wrong_contact",
    "asks_price",
    "asks_identity",
    "asks_other",
    "refuse",
    "withdraw_consent",
    "unclear",
]
LUNCH = ("canteen", "delivery", "outside", "own_food", "allowance", "nothing")
DECIDES = ("yes", "shared", "no")
SCHEMA = {
    "type": "object",
    "properties": {
        "intents": {"type": "array", "items": {"enum": INTENTS}, "minItems": 1, "maxItems": 4},
        "attendance": {"type": ["integer", "null"]},
        "lunch": {"enum": [*LUNCH, None]},
        "decides": {"enum": [*DECIDES, None]},
    },
    "required": ["intents", "attendance", "lunch", "decides"],
}


@dataclass(frozen=True)
class Understanding:
    intents: frozenset[str]
    attendance: int | None = None
    lunch: str | None = None
    decides: str | None = None


def read_answer(text: str) -> Understanding:
    """Accept only the agreed fields and values."""
    try:
        data = json.loads(text)
        found = Understanding(
            frozenset(data["intents"]), data["attendance"], data["lunch"], data["decides"]
        )
        valid = (
            bool(found.intents)
            and found.intents <= set(INTENTS)
            and (found.attendance is None or type(found.attendance) is int)
            and found.lunch in (*LUNCH, None)
            and found.decides in (*DECIDES, None)
        )
    except (ValueError, TypeError, KeyError) as error:
        raise ModelProblem("The model's answer has the wrong form.") from error
    if not valid:
        raise ModelProblem("The model's answer contains unknown values.")
    return found


def understand(
    question: str,
    statement: str,
    ai: dict,
    timeout_s: float | None = None,
    language: str = "de",
) -> Understanding:
    system = (PROMPTS / f"voice_prompt_{language}.txt").read_text(encoding="utf-8")
    user = ASKED[language].format(question, statement)
    return read_answer(ask_model(ai, system, user, SCHEMA, 120, timeout_s))
