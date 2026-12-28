"""Ask the local language model what a prospect meant. Its answer is only a suggestion.

The model sorts one statement into known categories. It never writes a reply, and the rules in
engines/outreach_engine decide what follows. Anything unexpected in its answer is refused here.
"""

import json
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import urllib3
from django.conf import settings

PROMPT = Path(__file__).parent / "copy" / "voice_prompt_de.txt"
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


class ModelProblem(Exception):
    """The model did not answer in time or not in the agreed form."""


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


def _post(
    body: dict | None, timeout_s: float | None = None, path: str = "/api/chat"
) -> urllib3.BaseHTTPResponse:
    """The only request to the model server. Without a body it only reads."""
    base = settings.VOICE["model_url"]
    if urlsplit(base).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ModelProblem("The model must run on this computer.")
    limit = urllib3.Timeout(total=timeout_s or settings.VOICE["model_timeout_s"])
    method = "GET" if body is None else "POST"
    try:
        return urllib3.request(
            method, f"{base}{path}", json=body, timeout=limit, retries=False, redirect=False
        )
    except urllib3.exceptions.HTTPError as error:
        raise ModelProblem("The model did not answer.") from error


def has_model(ai: dict) -> bool:
    """Whether the local server is running and has the campaign's model. Loads nothing."""
    try:
        reply = _post(None, timeout_s=1, path="/api/tags")
        return ai["model"] in {model["name"] for model in reply.json()["models"]}
    except (ModelProblem, ValueError, TypeError, KeyError):
        return False


def ask_model(
    ai: dict, system: str, user: str, schema: dict, words: int, timeout_s: float | None = None
) -> str:
    """One request to the model named in the campaign. A busy model gets one more try."""
    if ai.get("runtime") != "ollama" or not ai.get("model"):
        raise ModelProblem("The campaign names no local model.")
    body = {
        "model": ai["model"],
        "stream": False,
        "keep_alive": "15m",
        "format": schema,
        "options": {"temperature": 0, "num_ctx": ai.get("context", 4096), "num_predict": words},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    reply = _post(body, timeout_s)
    if reply.status == 503:
        time.sleep(0.5)
        reply = _post(body, timeout_s)
    if reply.status == 404:
        raise ModelProblem(f"The model {ai['model']} is not installed.")
    if reply.status != 200:
        raise ModelProblem(f"The model answered with status {reply.status}.")
    try:
        content = reply.json()["message"]["content"]
    except (ValueError, TypeError, KeyError) as error:
        raise ModelProblem("The model's answer has the wrong form.") from error
    if not isinstance(content, str):
        raise ModelProblem("The model's answer has the wrong form.")
    return content


def understand(
    question: str, statement: str, ai: dict, timeout_s: float | None = None
) -> Understanding:
    system = PROMPT.read_text(encoding="utf-8")
    user = f"Frage: {question} Antwort: {statement}"
    return read_answer(ask_model(ai, system, user, SCHEMA, 120, timeout_s))
